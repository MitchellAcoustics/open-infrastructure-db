"""Local HTTP servers that answer like the real portals, for offline tests."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


class FakeServer:
    """Base: serves `handle(path, query, headers) -> (status, headers, body)` on localhost."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                outer.requests.append(self.path)
                status, headers, body = outer.handle(
                    parsed.path, parse_qs(parsed.query), dict(self.headers)
                )
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_HEAD = do_GET  # noqa: N815

            def log_message(self, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def handle(self, path: str, query: dict, headers: dict) -> tuple[int, dict, bytes]:
        raise NotImplementedError

    @staticmethod
    def json(payload: Any, status: int = 200) -> tuple[int, dict, bytes]:
        return status, {"Content-Type": "application/json"}, json.dumps(payload).encode()


class FakeOpendatasoft(FakeServer):
    """An Opendatasoft portal holding `datasets` (catalogue records) and `files` (exports)."""

    API = "/api/explore/v2.1/catalog/datasets"

    def __init__(self, records: list[dict]) -> None:
        super().__init__()
        self.datasets = {record["dataset_id"]: record for record in records}
        self.files: dict[tuple[str, str], bytes] = {}
        self.formats = ["csv", "json", "geojson", "parquet", "shp", "xlsx"]
        self.keyed: dict[str, str] = {}  # dataset id -> key that unlocks its data
        self.status: int | None = None  # force every response to this status
        self.status_headers: dict[str, str] = {}

    def set_file(self, dataset_id: str, fmt: str, body: bytes, records: int, stamp: str) -> None:
        self.files[(dataset_id, fmt)] = body
        meta = self.datasets[dataset_id]["metas"]["default"]
        meta["records_count"] = records
        meta["data_processed"] = stamp

    def handle(self, path: str, query: dict, headers: dict) -> tuple[int, dict, bytes]:
        if self.status:
            return self.status, self.status_headers, b"{}"
        if not path.startswith(self.API):
            return 404, {}, b""
        parts = [p for p in path[len(self.API) :].split("/") if p]
        if not parts:
            limit = int(query.get("limit", ["10"])[0])
            offset = int(query.get("offset", ["0"])[0])
            records = list(self.datasets.values())
            return self.json(
                {"total_count": len(records), "results": records[offset : offset + limit]}
            )
        dataset_id = parts[0]
        if dataset_id not in self.datasets:
            return 404, {}, b""
        if len(parts) == 1:
            return self.json(self.datasets[dataset_id])
        if parts[1] == "exports" and len(parts) == 2:
            links = [{"rel": "self", "href": ""}] + [
                {"rel": fmt, "href": ""} for fmt in self.formats
            ]
            return self.json({"links": links})
        if parts[1] == "exports":
            fmt = parts[2]
            needed = self.keyed.get(dataset_id)
            authorised = headers.get("Authorization") == f"Apikey {needed}"
            if needed and not authorised:
                # The real portals answer 200 with a header-only or near-empty file.
                return 200, {}, b"a;b;c\n" if fmt == "csv" else b"PAR1\n\n"
            body = self.files.get((dataset_id, fmt))
            if body is None:
                return 404, {}, b""
            return 200, {"Content-Type": "application/octet-stream"}, body
        return 404, {}, b""
