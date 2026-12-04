"""Local HTTP servers that answer like the real portals, for offline tests."""

from __future__ import annotations

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


class FakeServer:
    """Base: serves `handle(path, query, headers) -> (status, headers, body)` on localhost."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        self.request_headers: list[dict[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                outer.requests.append(self.path)
                outer.request_headers.append(dict(self.headers))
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
        # dataset id -> record counts to report on the next requests, before the true one
        self.wrong_counts: dict[str, list[int]] = {}
        # Whether single-dataset answers say if the caller's key can read the data.
        self.reports_visibility = True
        self.status: int | None = None  # force every response to this status
        self.status_headers: dict[str, str] = {}

    def _authorised(self, dataset_id: str, headers: dict) -> bool:
        needed = self.keyed.get(dataset_id)
        return needed is None or headers.get("Authorization") == f"Apikey {needed}"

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
            record = copy.deepcopy(self.datasets[dataset_id])
            if self.reports_visibility:
                record["data_visible"] = self._authorised(dataset_id, headers)
            if self.wrong_counts.get(dataset_id):
                record["metas"]["default"]["records_count"] = self.wrong_counts[dataset_id].pop(0)
            return self.json(record)
        if parts[1] == "exports" and len(parts) == 2:
            links = [{"rel": "self", "href": ""}] + [
                {"rel": fmt, "href": ""} for fmt in self.formats
            ]
            return self.json({"links": links})
        if parts[1] == "exports":
            fmt = parts[2]
            if not self._authorised(dataset_id, headers):
                # The real portals answer 200 with a header-only or near-empty file.
                return 200, {}, b"a;b;c\n" if fmt == "csv" else b"PAR1\n\n"
            body = self.files.get((dataset_id, fmt))
            if body is None:
                return 404, {}, b""
            return 200, {"Content-Type": "application/octet-stream"}, body
        return 404, {}, b""


class FakeArcgisHub(FakeServer):
    """An ArcGIS Hub with its feature services and file items on the same server."""

    def __init__(self) -> None:
        super().__init__()
        self.items: dict[str, dict] = {}
        self.layers: dict[str, list[dict]] = {}  # service name -> layer infos
        self.features: dict[tuple[str, int], list[dict]] = {}
        self.files: dict[str, bytes] = {}
        self.max_page = 2000
        self.break_at: int | None = None  # fail feature queries from this offset on
        self.layers_status: int | None = None  # answer every layer listing with this status
        # Answer layer listings, layer reads and counts with this ArcGIS error under HTTP 200.
        self.error_code: int | None = None

    def add_service(self, item_id: str, title: str, layers: list[dict], **props) -> None:
        name = f"svc{len(self.layers)}"
        self.layers[name] = []
        for index, layer in enumerate(layers):
            features = layer.pop("features", [])
            self.features[(name, index)] = features
            self.layers[name].append(
                {
                    "id": index,
                    "name": layer.get("name", f"layer{index}"),
                    "geometryType": layer.get("geometryType", "esriGeometryPoint"),
                    "objectIdField": "FID",
                    "maxRecordCount": self.max_page,
                    # A field is a name, or a full field object with alias and description.
                    "fields": [
                        f if isinstance(f, dict) else {"name": f}
                        for f in layer.get("fields", ["FID", "NAME"])
                    ],
                    "drawingInfo": {"renderer": {"type": "simple"}},
                    "editingInfo": {"dataLastEditDate": layer.get("edited", 1736952914011)},
                }
            )
        self._add_item(
            item_id, title, "Feature Service", url=f"{self.url}/{name}/FeatureServer", **props
        )

    def add_file(self, item_id: str, title: str, kind: str, body: bytes = b"", **props) -> None:
        self._add_item(item_id, title, kind, url=None, **props)
        self.files[item_id] = body

    def _add_item(self, item_id: str, title: str, kind: str, **props) -> None:
        self.items[item_id] = {
            "id": item_id,
            "type": "Feature",
            "properties": {
                "title": title,
                "type": kind,
                "access": "public",
                "license": "CC-BY-4.0",
                "modified": 1796311607000,
                "snippet": f"About {title}",
                "tags": [],
                "source": None,
                "accessInformation": None,
                **props,
            },
        }

    def handle(self, path: str, query: dict, headers: dict) -> tuple[int, dict, bytes]:
        search = "/api/search/v1/collections/dataset/items"
        if path == search:
            if "sortBy" not in query:
                return self.json({"error": "sortBy is required"}, 400)
            limit = int(query["limit"][0])
            start = int(query.get("startindex", ["1"])[0])
            items = list(self.items.values())
            return self.json(
                {"numberMatched": len(items), "features": items[start - 1 : start - 1 + limit]}
            )
        if path.startswith(search + "/"):
            item = self.items.get(path[len(search) + 1 :])
            return self.json(item) if item else (404, {}, b"")
        if path.startswith("/content/") and path.endswith("/data"):
            return 200, {}, self.files[path.split("/")[2]]
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2 and parts[0] in self.layers and parts[1] == "FeatureServer":
            name = parts[0]
            if parts[2:] == ["layers"] and self.layers_status:
                return self.layers_status, {}, b""
            failed = {"error": {"code": self.error_code, "message": "Service unavailable"}}
            if parts[2:] == ["layers"]:
                if self.error_code:
                    return self.json(failed)
                return self.json({"layers": self.layers[name], "tables": []})
            index = int(parts[2])
            if len(parts) == 3:
                return self.json(failed if self.error_code else self.layers[name][index])
            features = self.features[(name, index)]
            if query.get("returnCountOnly") == ["true"] and self.error_code:
                return self.json(failed)
            if query.get("returnCountOnly") == ["true"]:
                return self.json({"count": len(features)})
            if query.get("orderByFields") != ["FID"] or query.get("outSR") != ["27700"]:
                return self.json({"error": {"code": 400, "details": ["invalid parameters"]}})
            offset = int(query.get("resultOffset", ["0"])[0])
            if self.break_at is not None and offset >= self.break_at:
                return 500, {}, b""
            size = min(int(query.get("resultRecordCount", ["2000"])[0]), self.max_page)
            page = features[offset : offset + size]
            payload = {"type": "FeatureCollection", "features": page}
            if offset + size < len(features):
                payload["properties"] = {"exceededTransferLimit": True}
            return self.json(payload)
        return 404, {}, b""


def point_feature(fid: int, x: float = 530000.0, y: float = 180000.0, **props) -> dict:
    return {
        "type": "Feature",
        "id": fid,
        "geometry": {"type": "Point", "coordinates": [x + fid, y + fid]},
        "properties": {"FID": fid, "NAME": f"site {fid}", **props},
    }
