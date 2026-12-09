---
title: Catalogue Datasets View - Plan
type: feat
date: 2026-12-04
topic: catalogue-datasets-view
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Catalogue Datasets View - Plan

## Goal Capsule

- **Objective:** An analyst can browse and filter every dataset the covered portals publish, with all of its catalogue metadata, from the DuckDB client they already use (a GUI such as DBeaver, the DuckDB CLI, or Python), and can join that list against the tables in their project.
- **Means:** A `datasets` view inside the machine catalogue file, written in a storage format DuckDB 1.5 tools can open, plus two ways to attach it next to a project database (KTD1, KTD2, KTD5, KTD6).
- **Product authority:** The repository owner. The settled decisions under Key Decisions are theirs.
- **Execution profile:** Changes to an existing module and its CLI, built in unit order on one branch and shipped as one pull request.
- **Stop conditions:** Stop and report if converting an existing catalogue file would lose rows from any table, or if DuckDB 1.5 cannot read the view as defined.
- **Finishing the work:** The implementing agent completes every unit and the offline test suite.
- **Open blockers:** None.

---

## Product Contract

### Summary

The machine catalogue gains a `datasets` view: one row per catalogued dataset, with every metadata field as its own column, plus whether it is archived on this machine, whether its portal still lists it, and when that portal was last listed.
The catalogue file is written in the DuckDB 1.5 format so GUI tools can open it.
`infradb catalogue attach` prints the catalogue's path and a ready-to-paste `ATTACH` statement, and `infradb.connect()` returns a Python DuckDB connection to the project database with the catalogue attached.

### Problem Frame

`infradb search` lists every dataset when given no words, but as a narrow summary with truncated titles. `--json` carries everything but is not a table.
The catalogue file already holds the full metadata, packed into the JSON column `entries.entry`, so querying it today means unpacking JSON by hand.
The catalogue file is also written by DuckDB 2.0 in its default format, which DuckDB 1.5-based tools such as DBeaver cannot open, even though the project database is deliberately written in the 1.5 format for exactly those tools.

### Key Decisions

- **The view lives in the machine catalogue, not the project database.** (session-settled: user-directed — chosen over copying a catalogue snapshot into `infrastructure.duckdb` at build time: a snapshot needs a rebuild after every catalogue refresh and makes the project database depend on the building machine's catalogue, breaking reproducible builds from pins.) Governs R1, R7, R8.
- **Two attach helpers: a printed ATTACH statement and a Python connect function.** (session-settled: user-directed — chosen over an `infradb sql` shell command, which needs the separately installed DuckDB CLI; the user mainly queries from a GUI.) Governs R7, R8.

### Requirements

**The datasets view**

- R1. The catalogue holds a view named `datasets` with one row per catalogued dataset, including datasets removed from their portal.
- R2. The view has one column per catalogue entry field: portal, dataset id, reference (`<portal>/<dataset>`), title, description, company, sector, licence, access, readable, formats, fields, keywords, records count, last updated on the portal, has geometry.
- R3. The view shows, per dataset, whether its portal still lists it, whether any version is archived on this machine, how many versions are archived, when the latest was retrieved, and when its portal was last listed successfully.
- R4. The view reflects the latest `infradb catalogue refresh` and archived versions without any further command.

**Opening the catalogue from other tools**

- R5. A catalogue file created or used by this version opens in DuckDB 1.5 tools, including the `datasets` view.
- R6. An existing catalogue file written in the newer format is converted the first time this version opens it, keeping every row of every table.
- R7. `infradb catalogue attach` prints the catalogue's path and a read-only `ATTACH` statement that can be pasted into any DuckDB client.
- R8. A Python function returns a DuckDB connection to the current project's database, read-only, with the catalogue attached read-only under a fixed name, so one query can join `datasets` with project tables.
- R9. When another program holds the catalogue open, any `infradb` command that needs it (including `search` and `show`) fails with a message naming the catalogue file and saying to close or detach it in that program, not a DuckDB traceback.

### Acceptance Examples

- AE1. **Covers R3.** Given a dataset with two archived versions, the view shows it as archived with a count of 2 and the later retrieval time. A dataset never fetched shows not archived, a count of 0 and no retrieval time.
- AE2. **Covers R6.** Given a catalogue file written by DuckDB 2.0 holding entries, listings and archive rows, when any `infradb` command opens it, the file afterwards reports storage version 1.5 and holds the same rows.
- AE3. **Covers R9.** Given DBeaver holds the catalogue attached, when the analyst runs `infradb catalogue refresh`, the command exits with status 1 and an error that names the catalogue file and says to close or detach it.

### Scope Boundaries

- No `infradb sql` shell command.
- No change to `infradb search` or `infradb show` output.
- No copy of the catalogue in the project database, and no "in this project" column in the view. That is a join against `_infradb_tables` once both are attached.
- Considered and not built: opening the catalogue read-only for commands that only read it, so `search` works while another client holds a read-only attach. Every open applies the schema and recreates the view (KTD1), commands that write (`refresh`, `add`) would still fail, and R9's clear error plus the documented "detach or close first" rule (U3, U5) covers both. Revisit if analysts report `search` failing while a GUI or `infradb.connect()` session is open.

### Sources

- DuckDB 2.0.1 (pinned `duckdb>=2.0,<2.1` in `pyproject.toml`) writes new files as storage `v2.0.0+`. DuckDB 1.5.6 fails to open them ("version number 69, but we can only read versions between 64 and 68"). Checked on 2026-12-04.
- A file attached with `STORAGE_VERSION 'v1.5.0'` opens in DuckDB 1.5.6, including a view that unpacks JSON with `->>` and casts a JSON array to `VARCHAR[]`. Reopening it later with a plain `duckdb.connect(path)` and writing keeps it at 1.5.
- Attaching an existing v2 file with `STORAGE_VERSION 'v1.5.0'` raises "The storage version of an existing database cannot be lowered". `COPY FROM DATABASE` from a v2 file into a new v1.5 file copies tables and views, and the result opens in 1.5.6.
- A second process holding a read-only attach blocks a writer with `IO Error: Could not set lock on file ... Conflicting lock is held in <program> (PID n)`.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **`datasets` is a view, not a table.** It is defined in the catalogue schema over `entries`, `archive` and `listings`, so it is always current (R4) and needs no refresh logic of its own. It is recreated on every open (`CREATE OR REPLACE VIEW`) so a later version of the tool can change its columns. Governs R1–R4.
- KTD2. **List fields are DuckDB lists.** `formats`, `fields` and `keywords` are `VARCHAR[]`, so they can be filtered with list functions. DBeaver shows a list column as text, so nothing is lost for GUI browsing. The portal's `updated` stamp stays text as published, because portals format it differently.
- KTD3. **One storage version for every database the tool writes.** `STORAGE_VERSION` moves from `project.py` to a shared home that both `project.py` and `catalogue.py` use, so the catalogue and project database cannot drift apart. Governs R5.
- KTD4. **Convert a newer-format catalogue by copy and swap.** On open, a file whose storage version is newer than KTD3's is attached read-write and checkpointed, so any pending `.wal` is folded into it, then copied with `COPY FROM DATABASE` into a sibling `.partial` file written in the pinned version. A `.wal` left beside the original would no longer match the swapped-in file and would make every later open fail, so the swap refuses to run while one remains. The row count of every table is checked against the original, and the copy then replaces the original, following `write_database`'s partial-then-replace pattern in `src/infradb/project.py`. A failed or mismatched copy leaves the original untouched and raises an `InfradbError`. The archive table records local history that a refresh cannot regenerate, so the file is never discarded. Governs R6.
- KTD5. **`infradb catalogue attach` prepares the file, then prints; it never holds the catalogue open.** It opens and closes the catalogue once through `catalogue._open`, so the file is created or converted and the view exists before any other client sees it. It then prints the path and `ATTACH '<path>' AS catalogue (READ_ONLY);`, with the path SQL-quoted by `readers.literal`. Printing works with every client and needs no running process. Governs R5, R7.
- KTD6. **`infradb.connect()` prepares the catalogue through `catalogue._open`, then opens the project database itself, read-only, as the main database.** The `_open` pass gives it the same conversion, view and R9 lock error as every other command. Project tables keep their plain names and the catalogue is reached as `catalogue.datasets`. The spatial extension is loaded as `readers.connect` loads it, so geometry columns work. The project is found from a path argument or by `project.find_root` from the working directory. Governs R8.
- KTD7. **Lock conflicts become an `InfradbError` at the single place the catalogue is opened (`catalogue._open`).** The existing CLI handler then prints it as one line. Governs R9.

### High-Level Technical Design

How the catalogue is opened after this change:

```mermaid
flowchart TB
  A[catalogue open] --> B{file exists?}
  B -->|no| C[create with pinned storage version]
  B -->|yes| D{storage version newer than pinned?}
  D -->|yes| E[copy into .partial at pinned version]
  E --> F{row counts match?}
  F -->|no| G[remove .partial, raise InfradbError]
  F -->|yes| H[replace original with copy]
  D -->|no| I[open]
  C --> J[apply schema and recreate datasets view]
  H --> J
  I --> J
  A -.lock held by another program.-> K[raise InfradbError naming the file]
```

### Assumptions

- Analysts mostly use DuckDB 1.5-or-later clients, as the README already requires for the project database.
- Converting a catalogue file takes negligible time at the current size (a few thousand entries).

### Deferred to Implementation

- How the storage version is read on open (for example `duckdb_databases().tags`) and whether the check runs once per process.
- How a lock error is recognised. The DuckDB message differs by platform, so match on what DuckDB raises rather than exact text.
- Where the Python function lives (a new module exported as `infradb.connect`, or `project.py`), keeping `infradb/__init__.py` free of import cycles.

---

## Implementation Units

### U1. Write the catalogue in the pinned storage format

- **Goal:** New catalogue files are written in the DuckDB 1.5 format, existing newer files are converted in place, and lock conflicts give a clear error.
- **Requirements:** R5, R6, R9. KTD3, KTD4, KTD7.
- **Dependencies:** None.
- **Files:** `src/infradb/catalogue.py`, `src/infradb/project.py`, `src/infradb/readers.py` (or another shared home for the constant), `tests/test_catalogue.py`.
- **Approach:**
  1. Move `STORAGE_VERSION` to a shared module and import it in `project.write_database`.
  2. In `catalogue._open`, create a missing file through `ATTACH ... (STORAGE_VERSION ...)`, convert a newer existing file per KTD4 (read-write attach and `CHECKPOINT` before the copy, no `.wal` left before the swap), then open as today.
  3. Catch DuckDB's lock-conflict error in `_open` and raise `InfradbError` per R9.
- **Patterns to follow:** `project.write_database` for the partial-file-then-replace swap and `STORAGE_VERSION` use.
- **Test scenarios:**
  - After `catalogue refresh` on a fresh machine, the catalogue file reports storage version 1.5.
  - Covers AE2. A catalogue file built with DuckDB 2.0's default format, holding entries, a listing and two archive rows, is opened by `infradb search`. It now reports 1.5 and holds the same rows, and `search` shows the dataset as archived.
  - Covers AE3. While a separate Python process holds the catalogue attached, `infradb catalogue refresh` exits with status 1 and an error that names the catalogue path. Use a subprocess, because two connections in the same process share one DuckDB instance and never conflict.
  - A v2 catalogue file left with a pending `.wal` (a process killed mid-write) converts, the `.wal` is gone, and the file reopens with the rows the WAL held.
  - When the copy's row counts do not match the original (for example, by forcing a table to be skipped), the original file is unchanged, no `.partial` file is left behind, and the command fails with an `InfradbError`.
- **Verification:** The catalogue tests pass and the existing catalogue, command and end-to-end tests still pass unchanged.

### U2. Add the `datasets` view

- **Goal:** The catalogue exposes every dataset with full metadata as a flat view.
- **Requirements:** R1–R4. KTD1, KTD2.
- **Dependencies:** U1.
- **Files:** `src/infradb/catalogue.py`, `tests/test_catalogue.py`.
- **Approach:** Add the view to the schema applied in `_open`. It reads `entries.entry` JSON for the entry fields, joins an aggregate of `archive` per dataset, and joins `listings` per portal. Column names follow `CatalogueEntry` field names, with `ref` and the R3 columns added.
- **Patterns to follow:** `CatalogueEntry` in `src/infradb/connectors/base.py` for the field list. `catalogue._versions` for how archive rows map to datasets.
- **Test scenarios:**
  - After a refresh against the fake portals, `SELECT count(*) FROM datasets` equals the number of entries, and every R2 column is present with the type KTD2 gives it.
  - A dataset's `fields` and `keywords` come back as lists matching the `CatalogueEntry` the fake portal produced.
  - Covers AE1. After `record_version` twice for one dataset, its row shows archived, a count of 2 and the later retrieval time. An unfetched dataset shows not archived, 0 and NULL.
  - A dataset dropped from its portal on a second refresh still appears, with `removed` true.
  - `portal_listed_at` matches the time recorded for the portal's last successful listing.
  - The view is readable by DuckDB 1.5: open the refreshed catalogue file in a DuckDB 1.5 subprocess and select from `datasets`. Skip this test when no DuckDB 1.5 is available, because the test environment pins DuckDB 2.
- **Verification:** The view answers the queries above from a fresh refresh with no other command run.

### U3. Add `infradb catalogue attach`

- **Goal:** One command prints what a GUI or the DuckDB CLI needs to reach the catalogue.
- **Requirements:** R7. KTD5.
- **Dependencies:** U1.
- **Files:** `src/infradb/cli.py`, `docs/commands.md` (regenerated by `scripts/command_docs.py`), `tests/test_catalogue.py`.
- **Approach:** Add a command to the existing `catalogue` group. It opens and closes the catalogue through `catalogue._open` per KTD5, then prints the catalogue path, the `ATTACH` statement, and one line saying that while any client holds the catalogue, every `infradb` command that uses it fails until that client detaches or closes its connection. When the catalogue holds no entries, it also prints the existing hint to run `infradb catalogue refresh`.
- **Patterns to follow:** `catalogue_refresh` in `src/infradb/cli.py` for the group command shape.
- **Test scenarios:**
  - With `INFRADB_HOME` set, the output contains the catalogue path and an `ATTACH` statement that names that path and `READ_ONLY`.
  - Running the printed statement in a fresh DuckDB connection and selecting from `catalogue.datasets` works after a refresh.
  - A path containing a single quote is quoted so the statement still runs.
  - Starting from a DuckDB 2.0-format catalogue with no `datasets` view, `catalogue attach` leaves the file at storage version 1.5 with the view present, and the printed statement then works.
- **Verification:** The command reference test passes after regenerating `docs/commands.md`.

### U4. Add `infradb.connect()`

- **Goal:** Python users get the project database and the catalogue in one connection.
- **Requirements:** R8. KTD6.
- **Dependencies:** U1, U2.
- **Files:** `src/infradb/__init__.py`, a new or existing module for the function, `tests/test_commands.py` or a new `tests/test_connect.py`.
- **Approach:** Open and close the catalogue through `catalogue._open` per KTD6, then open the project's `infrastructure.duckdb` read-only, load spatial, and attach the catalogue read-only as `catalogue`. Outside a project with no path given, raise the existing `ProjectError` from `find_root`. When the project database has not been built yet, raise an error that says to run `infradb build`.
- **Patterns to follow:** `readers.connect` for loading spatial. The `root` fixture in `tests/test_commands.py` for a built project against the fake portals.
- **Test scenarios:**
  - In a project with one added dataset, a query joining `_infradb_tables` to `catalogue.datasets` on portal and dataset returns that dataset's title.
  - Project tables are reachable by their plain names.
  - Writing to the connection fails, because both databases are read-only.
  - Called outside a project, it raises the "not inside an infradb project" error.
  - Called in a project that has not been built, it raises an error naming `infradb build`.
  - With a DuckDB 2.0-format catalogue on the machine, the returned connection can select from `catalogue.datasets`.
- **Verification:** The new tests pass and `import infradb` still works without circular-import errors.

### U5. Document querying the catalogue

- **Goal:** The README shows how to browse the catalogue and join it to project tables.
- **Requirements:** R7, R8.
- **Dependencies:** U3, U4.
- **Files:** `README.md`.
- **Approach:** Extend the existing query section, beside the project `ATTACH` example. Show `infradb catalogue attach`, a sample query on `catalogue.datasets`, a join to `_infradb_tables`, and the Python function. State that the catalogue, like the database, opens in DuckDB 1.5 or later, and that while any client holds it open, every `infradb` command that uses it fails. Python users close the `infradb.connect()` connection before running `infradb` commands.
- **Test expectation:** none -- documentation only.
- **Verification:** The SQL in the README runs against a refreshed catalogue and a built project.

---

## Verification Contract

| Gate | Command | Applies to |
| --- | --- | --- |
| Offline tests | `uv run pytest` | All units |
| Lint and format | `uv run ruff check` and `uv run ruff format --check` | All units |
| Type check | `uv run pyrefly check` | All units |
| Command reference | `uv run python scripts/command_docs.py --check` (also run by `tests/test_command_docs.py`) | U3 |
| DuckDB 1.5 compatibility | Open a refreshed catalogue with DuckDB 1.5 in a separate environment and select from `datasets` | U1, U2 |

---

## Definition of Done

- Every requirement R1–R9 is met and its unit's tests pass.
- The full offline suite, lint, format and type checks pass.
- A catalogue file from before this change is converted with no row lost.
- The Verification Contract's DuckDB 1.5 compatibility gate passes on a freshly refreshed catalogue.
- `docs/commands.md` matches the CLI help.
- No abandoned experimental code is left in the diff.
