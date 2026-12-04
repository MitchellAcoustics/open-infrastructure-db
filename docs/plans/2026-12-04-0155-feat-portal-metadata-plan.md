---
title: Portal Metadata in Projects - Plan
type: feat
date: 2026-12-04
topic: portal-metadata
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-plan-bootstrap
execution: code
---

# Portal Metadata in Projects - Plan

## Goal Capsule

- **Objective:** An analyst querying a project database can see what each column means and what each dataset is (its description, coverage, subject and update frequency) without going back to the portal, and that information is versioned with the project.
- **Product authority:** The repository owner. Decisions marked `session-settled` below were made by them in the planning conversation.
- **Means:** Save each portal's metadata record beside the pinned original, and map it into the database at build time (KTD1, KTD4).
- **Execution profile:** Additive change to an existing tool, built unit by unit on branch `feat/portal-metadata`, shipped as one pull request against `claude/uk-infra-open-data-y5liky`.
- **Stop conditions:** Stop and ask if saving metadata cannot be made all-or-nothing with the download (R6), if column comments break the reproducible build (R10), or if a portal's record shape contradicts Dependencies / Assumptions.
- **Finishing the work:** The implementing agent completes every unit, the offline suite, and the live checks in the Verification Contract that this session's portal access allows.
- **Open blockers:** None.

---

## Product Contract

### Summary

Every pinned dataset gets the portal's metadata record saved beside its pointer file and committed.
The project database gains column descriptions, as comments on the columns and as a columns table, and dataset-level metadata on the existing table list.
`infradb refresh` picks up metadata edits even when the data is unchanged.

### Problem Frame

A project database holds each dataset's rows and four provenance columns.
It says nothing about what a column means, what area a dataset covers, or how often it updates.
That information is on the portals: column descriptions are filled for 539 of 1,266 sampled columns on UK Power Networks, 812 of 1,137 on SP Energy Networks and 1,175 of 1,370 on Cadent.
It is not versioned with the data and a portal can edit it at any time, so an analyst reading an old project cannot tell what a column meant when the data was retrieved.

### Key Decisions

- KD1. Column descriptions appear both as DuckDB column comments and in a columns table. (session-settled: user-approved — chosen over a columns table only or comments only: comments show in `DESCRIBE` and database clients, the table allows search and joins and holds the label and published name.) Governs R7, R8.
- KD2. A refresh that finds unchanged data but edited metadata takes the edits; licence and access stay as first retrieved for that data version. (session-settled: user-approved — chosen over freezing metadata with the data version, or taking all metadata including terms: corrected descriptions should reach analysts while a pinned version keeps its terms.) Governs R4, R5.
- KD3. The machine catalogue, `infradb search` and `infradb show` do not change. (session-settled: user-approved — chosen over enriching `show` or the whole catalogue: this work covers datasets in a project.) Governs Scope Boundaries.
- KD4. Datasets pinned before this feature gain metadata at their next refresh; there is no backfill command. (session-settled: user-approved — chosen over a backfill command: refresh already takes metadata when data is unchanged.) Governs R3, R11.
- KD5. Text is kept as published, including HTML markup. (session-settled: user-approved — chosen over stripping markup: the tool never changes a value.) Governs R9.
- KD6. If metadata cannot be fetched, the add or refresh fails as a whole. (session-settled: user-approved — chosen over pinning data without metadata: a version and its metadata are captured together.) Governs R6.
- KD7. Each portal's native fields are mapped into common columns; Dublin Core is not the organising model. (session-settled: user-approved — chosen over organising around Dublin Core: Stream has no Dublin Core block and many Dublin Core fields are constant within a portal.) Governs R8, R9.
- KD8. Metadata is committed to the project repository for every dataset, including datasets shared under an agreement or readable only with a key, and the README says so. (session-settled: user-directed — chosen over managing metadata through DVC, for all datasets or only restricted ones, and over not saving restricted datasets' metadata: committed files give readable diffs and always restore, with one code path.) Governs R1, R13.

### Requirements

Capture

- R1. `infradb add` saves the portal's metadata record for the dataset in a committed file beside its pointer file.
- R2. The saved record holds what the portal publishes about the dataset and its columns, as published, except fields that change without anyone editing the metadata (KTD2).
- R3. `infradb refresh` saves the record for a dataset that has none.
- R4. When `infradb refresh` finds the data unchanged and the record different, it saves the new record, rebuilds the database and reports the table as `metadata updated`.
- R5. The licence and access recorded for a pinned data version do not change when only metadata changes.
- R6. If the record cannot be fetched or the rebuild fails, the command fails for that table and leaves its pointer file, saved record and database as they were.
- R13. The README states that the repository holds the descriptions and column descriptions of every pinned dataset, restricted ones included, and so should be shared only with people entitled to see them.
- R12. `infradb restore` uses the committed record and never replaces it from the portal. `infradb remove` deletes it.

Database

- R7. Each table column that the portal describes carries that description as a column comment. A column with no description and a label that differs from its published name carries the label. The four provenance columns carry fixed comments, and each table's comment is its dataset title.
- R8. A table `_infradb_columns` has one row per column of every dataset table: table, column, position, published name, label, description, portal type and stored type.
- R9. `_infradb_tables` gains per-dataset columns: title, description, publisher, licence, access, subject, coverage, update frequency, issued date and source link. A value the portal does not publish is null. Licence and access are those of the pinned version (R5).
- R10. Builds stay reproducible: identical inputs give the same metadata tables, row for row and in the same order, and the same comments. (A DuckDB file is not byte-identical between builds, as the first plan records, so the file's bytes are not compared.)
- R11. A dataset with no saved record builds as today, with null metadata and no portal-derived comments.

### Acceptance Examples

- AE1. **Covers R1, R7, R8.** Given a UK Power Networks dataset whose portal record describes column `name` as "Licence area name", when it is added, then `DESCRIBE` shows that text on the `name` column and `_infradb_columns` has a row for it with the same description.
- AE2. **Covers R4, R5.** Given a pinned dataset whose portal description is edited and whose licence text is changed while its data is not, when it is refreshed, then the table is reported as `metadata updated`, the new description is in the database, and the licence in `_infradb_tables` is unchanged.
- AE3. **Covers R6.** Given the portal's metadata request fails during `add`, then the add fails naming the dataset, and no raw file, pointer file or metadata file for it exists.
- AE4. **Covers R11, R3.** Given a project created before this change, when it is built, then the build succeeds with null metadata; when it is then refreshed, each table gains its saved record.
- AE5. **Covers R9.** Given a Stream dataset, then its row in `_infradb_tables` has its title, HTML description, tags and publisher, null update frequency, and its columns have no descriptions.

### Scope Boundaries

- The machine catalogue, `search` and `show` are unchanged (KD3).
- No backfill command (KD4).
- No cleaning, translation or interpretation of metadata text (KD5).
- Shapefile column names are truncated by the format; matching them to portal column names is deferred. Such columns have null label and description.
- Descriptions of Stream columns that appear only inside a dataset's prose description are not extracted.

### Dependencies / Assumptions

- Opendatasoft's single-dataset record (`/api/explore/v2.1/catalog/datasets/<id>`) carries `metas` (templates `default` and `dublin-core`; some portals add `dcat`, `inspire`, `custom`) and `fields[]` with `name`, `label`, `description`, `type`. Verified live on all three portals.
- Parquet exports name columns by the portal's field `name`. Verified on one UKPN and one SPEN dataset.
- Stream feature layers publish field `alias` but no field descriptions (0 of 98 fields in eight Anglian Water layers). Item properties carry `description` (HTML), `snippet`, `tags`, `categories`, `source`, `accessInformation`, `created`.
- DuckDB keeps column and table comments in a database written with `STORAGE_VERSION 'v1.5.0'`. Verified.
- Assumed, to confirm in U2: a file placed in `data/raw/<portal>/` that DVC does not track is not git-ignored.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **The saved file holds the portal's record, not a mapped view.** `data/raw/<portal>/<dataset>.metadata.json` is JSON with `portal`, `dataset` and `record` (Opendatasoft: the dataset record; ArcGIS: `{"item": <item properties>, "layer": <layer subset>, "layer_count": <n>}`, the count read from the service's `/layers` listing the connector already uses), keys in the portal's order, two-space indent, non-ASCII kept. The file name uses the same dataset-to-file-name rule as `fetch.raw_path`, without the data format, so it survives a format change. Mapping happens at build (KTD4), so a mapping fix in a later tool release applies without refetching, and the project's locked tool version keeps builds reproducible.
- KTD2. **Fields that change without a metadata edit are dropped before saving.** Otherwise every refresh would report a change. Opendatasoft: `metas.default.records_count`, `data_processed`, `metadata_processed`, `modified`, and top-level `data_visible`. ArcGIS item: `numViews`, `lastViewed`, `numRatings`, `avgRating`, `numComments`, `scoreCompleteness`, `size`, `modified`, `apiToken1ExpirationDate`, `apiToken2ExpirationDate`. ArcGIS layer: keep only `name`, `description`, `copyrightText`, `geometryType` and `fields[]` (`name`, `alias`, `type`, `description`). The data-change signals among these are already recorded in the pointer file's `meta` block.
- KTD3. **"Metadata changed" means the saved file's bytes would differ.** Capture renders the new record and compares it with the file. No timestamp is stored in the file, so an unchanged record never produces a diff.
- KTD4. **Connectors gain two things: a fetch and a pure mapping.** `metadata_record(dataset_id) -> dict` fetches and applies KTD2. A module-level `describe(saved: dict, portal: Portal, dataset_id: str)` per connector type turns a saved record into common dataset fields and per-column fields with no network access and no key, dispatched by portal type from `connectors/__init__.py`. `write_database` calls only the mapping.
- KTD5. **Capture is its own function, called from two places.** `metadata.capture(root, portal, dataset_id) -> bool` (changed or not) is called by `fetch.fetch` after the download validates and before the pointer's `meta` is written, and by `_refresh_one` on its `unchanged` path, which never reaches `fetch.fetch`. `fetch.fetch` returns the result as `metadata_changed` on `Fetched`; `_refresh_one` uses that on the `same data` path to decide on the rebuild and the `metadata updated` result, since a second capture there would see no difference. `fetch.fetch` skips capture when `expect_checksum` is given, which is how `restore` calls it (R12).
- KTD6. **Rollback follows the existing pattern, on every failure path.** `fetch._roll_back` restores the previous metadata file's text, or deletes a new one. `_refresh_one` reads the previous metadata text before any capture or `fetch.fetch`; whenever a rebuild then fails (metadata-only, re-published data, or new data) it restores that text, or deletes the file if there was none, before rebuilding. `project.add`'s build-failure handler also deletes the metadata file.
- KTD7. **Columns are matched by published name.** `data/tidy/<table>.schema.json` already maps published to stored names. `_infradb_columns` is built from it for every column, joined to the portal's column info on exact published name. Licence and access for `_infradb_tables` come from the pointer file's `meta` block.
- KTD8. **Mapping of native fields.**

  | Common column | Opendatasoft | ArcGIS Hub |
  |---|---|---|
  | title | `metas.default.title` | item `title`; when `layer_count` is more than one, `<title> - <layer name>`, as the catalogue titles it |
  | description | `metas.default.description` | item `description`, else `snippet` |
  | publisher | `metas.default.publisher` | item `source`, else `accessInformation` |
  | subject (list) | `default.keyword` + `default.theme` + `dublin-core.subject`, de-duplicated in that order | `tags` + `categories` |
  | coverage | first present of `dublin-core.spatial`, `dublin-core.coverage`, `custom.geographic-coverage`, `default.territory`; a list is joined with `; ` | null |
  | update_frequency | `default.update_frequency`, else `dublin-core.accrualPeriodicity` | null |
  | issued | `dublin-core.issued` | item `created` as an ISO 8601 UTC string |
  | source_url | `<portal url>/explore/dataset/<id>/` | `<portal url>/datasets/<item id>` |
  | column label | `fields[].label` | `fields[].alias` |
  | column description | `fields[].description` | `fields[].description` when a non-empty string |
  | column portal type | `fields[].type` | `fields[].type` |

  All are stored as text (`subject` as `VARCHAR[]`), unchanged.

### High-Level Technical Design

```
add / refresh (new data)      refresh (no new data)            build / restore
  fetch.fetch                   _refresh_one                     write_database
    download + validate           metadata.capture                 for each table:
    metadata.capture   ───────►   changed? save, build,            read saved record (if any)
    write pointer meta            report "metadata updated"        connectors.describe(...)
    (rollback restores file)      (rollback restores file)         fill _infradb_tables row
                                                                   rows into _infradb_columns
                                                                   COMMENT ON TABLE / COLUMN
```

Directional only. The tidy stage and its run cache are untouched: metadata is not a tidy input, and the build stage already always runs.

### Risks and Dependencies

- A portal adds a new volatile field, so refresh reports `metadata updated` every time. Mitigation: KTD2's lists live in one place per connector, and the README says how to report it.
- Comments or the new table make the database file differ between identical builds. Mitigation: R10's test; rows are inserted in map order and column position order.
- An Opendatasoft `description` or column description can be long HTML; comments have no practical length limit in DuckDB, so no truncation.

### Sources

- Live samples of the first 100 datasets per Opendatasoft portal and eight Stream layers, taken in the planning session.
- `docs/plans/2026-12-03-1706-feat-infrastructure-dataset-manager-plan.md`: KTD2 (pointer `meta`), KTD9 (tidy rules), R9/R10 (published names, provenance).

---

## Implementation Units

### U1. Connector metadata: fetch and mapping

- **Goal:** Each connector can fetch a dataset's metadata record and map a saved record to common fields.
- **Requirements:** R2, R8, R9
- **Dependencies:** None
- **Files:** `src/infradb/connectors/base.py`, `src/infradb/connectors/opendatasoft.py`, `src/infradb/connectors/arcgis_hub.py`, `src/infradb/connectors/__init__.py`, `tests/connectors/test_opendatasoft.py`, `tests/connectors/test_arcgis_hub.py`, `tests/fakeportal.py`
- **Approach:** Add pydantic models for the mapped result (dataset fields of KTD8; a list of columns with published name, label, description, portal type) to `base.py`, and `metadata_record` to the `Connector` protocol. Implement KTD2 and KTD4 in each connector. The ArcGIS record for a non-layer item (a CSV file) has `item` only and maps to no columns. Extend the fake portals so tests can give a dataset `metas`, `fields` and layer field aliases; the fake ArcGIS layer's fields currently carry `name` only.
- **Test scenarios:**
  - An Opendatasoft record with `default`, `dublin-core` and `custom` blocks maps every row of KTD8, including the fallbacks (`accrualPeriodicity` when `update_frequency` is absent; `coverage` from each of its four sources in order).
  - `subject` keeps order and drops duplicates across keyword, theme and Dublin Core subject.
  - A description containing HTML is returned unchanged. Covers KD5.
  - The saved Opendatasoft record contains none of KTD2's volatile fields and all other published keys.
  - Two fetches of a record whose only differences are volatile fields give equal records.
  - An ArcGIS layer dataset maps title, description (falling back to `snippet`), tags plus categories, publisher, `created` as an ISO string, and aliases as labels; update frequency and coverage are null. Covers AE5.
  - A layer of a two-layer ArcGIS item is titled `<title> - <layer name>`; a single-layer item keeps the item title.
  - An ArcGIS field description that is an empty string or not a string maps to null.
  - A portal error while fetching the record raises `PortalError`.
- **Verification:** Connector tests pass.

### U2. Capture with add and refresh

- **Goal:** The record is saved, updated and removed together with the pin, all-or-nothing.
- **Requirements:** R1, R3, R4, R5, R6, R12
- **Dependencies:** U1
- **Files:** `src/infradb/metadata.py` (new), `src/infradb/fetch.py`, `src/infradb/project.py`, `src/infradb/cli.py`, `tests/test_metadata.py` (new), `tests/test_fetch.py`, `tests/test_project.py`, `tests/test_restore.py`
- **Approach:** `metadata.py` owns the file path, rendering (KTD1), reading, and `capture` (KTD3, KTD5). Wire it into `fetch.fetch` and `fetch._roll_back` (KTD6). In `_refresh_one`, on the `unchanged` and `same data` paths call `capture`; when it reports a change, rebuild and return an `Outcome` with result `metadata updated`, restoring the file and rebuilding if the build fails. `Outcome` results are printed by `cli._report`; check it needs no change beyond the new result text. `project.remove` deletes the file. Confirm the git-ignore assumption with a test that the file appears in `git status` after `add`.
- **Test scenarios:**
  - After `add`, the metadata file exists beside the pointer, holds the portal's record, and is listed by `git status` as untracked rather than ignored. Covers R1.
  - The metadata request failing during `add` leaves no raw file, pointer file or metadata file. Covers AE3.
  - A failed download over an existing pin leaves the earlier metadata file's bytes unchanged.
  - Refresh with unchanged stamp and unchanged record reports `unchanged` and leaves the file's bytes and modification unchanged in git.
  - Refresh with unchanged stamp and an edited description reports `metadata updated`, rewrites the file, and leaves the pointer file's bytes unchanged. Covers AE2, R5.
  - Refresh when the portal re-published identical data with an edited record reports `metadata updated`.
  - Refresh with new data saves the new record and reports `updated`.
  - Refresh of a pin that has no metadata file creates it and reports `metadata updated`. Covers AE4.
  - A metadata-only refresh whose rebuild fails restores the previous file and reports the failure.
  - A build that fails during `add` leaves no metadata file.
  - A build that fails after a new-data refresh leaves the earlier metadata file's bytes unchanged.
  - The metadata request failing during a no-new-data refresh reports that table as `failed` and changes nothing.
  - `restore` of a commit whose portal record has since changed leaves the committed metadata file unchanged. Covers R12.
  - `remove` deletes the metadata file.
- **Verification:** Fetch, project, restore and metadata tests pass.

### U3. Metadata in the database

- **Goal:** The database carries dataset metadata, a columns table and comments.
- **Requirements:** R7, R8, R9, R10, R11
- **Dependencies:** U1, U2
- **Files:** `src/infradb/project.py`, `tests/test_project.py`, `tests/test_end_to_end.py`
- **Approach:** In `write_database`, extend `_infradb_tables` with the columns of R9 after its existing ones, create `_infradb_columns` (R8) from each table's schema file joined to the mapped columns (KTD7), and issue `COMMENT ON TABLE` and `COMMENT ON COLUMN` with values passed safely as literals through `readers.literal`. Add a `COLUMN_LIST = "_infradb_columns"` constant. Provenance columns appear in `_infradb_columns` with fixed descriptions and null published name. Insert rows in map order and column position order.
- **Test scenarios:**
  - A described column has its description as its comment and in `_infradb_columns`; an undescribed column with a differing label has the label as its comment; an undescribed column with no differing label has no comment. Covers AE1, R7.
  - A description containing a single quote and HTML is stored unchanged in both places.
  - The four provenance columns have comments, and the table's comment is the dataset title.
  - `_infradb_columns` has exactly one row per column of each dataset table, with positions matching `DESCRIBE` order and stored types matching the table.
  - `_infradb_tables` holds the mapped values of KTD8, with licence and access equal to the pointer file's `meta` block.
  - A table with no metadata file builds with null metadata columns, rows in `_infradb_columns` with null label and description, and comments only on provenance columns. Covers AE4, R11.
  - Building twice from the same inputs gives the same metadata tables, in the same order, and the same comments. Covers R10.
  - The end-to-end test's join query still passes and a query joining `_infradb_columns` to `_infradb_tables` returns the added dataset's columns.
- **Verification:** Project and end-to-end tests pass.

### U4. Documentation

- **Goal:** The README tells an analyst where metadata is and how it changes.
- **Requirements:** R1, R4, R7, R8, R9, R13
- **Dependencies:** U2, U3
- **Files:** `README.md`, `docs/commands.md`
- **Approach:** Add the metadata file to the project files table; describe the comments, `_infradb_columns` and the new `_infradb_tables` columns with a short example query; explain `metadata updated`, that terms stay with the data version, that text is as published, and that Stream has no column descriptions. State R13 in the section on restoring and sharing, beside the existing `--include-restricted` guidance. If any command help text changes, regenerate with `uv run python scripts/command_docs.py`.
- **Test scenarios:** Test expectation: none — documentation only; `tests/test_command_docs.py` already guards the generated reference.
- **Verification:** `uv run python scripts/command_docs.py --check` passes.

---

## Verification Contract

| Gate | Command | Applies to |
|---|---|---|
| Locked install | `uv sync --locked` | Every unit |
| Lint | `uv run ruff check` and `uv run ruff format --check` | Every unit |
| Types | `uv run pyrefly check` | Every unit |
| Offline tests | `uv run pytest` | Every unit |
| Live check | In a scratch project outside the repository: `add` one small dataset from each of `ukpn`, `spen`, `cadent` and `stream`, then query `_infradb_columns` and `_infradb_tables` and run `refresh` twice | U1 to U3, once, by hand |

The live check passes when each Opendatasoft table shows at least one column description, the Stream table shows its title and tags, and the second `refresh` reports every table `unchanged`. If a portal cannot be reached or a key lacks access, record which and continue.

## Definition of Done

- Every requirement is covered by a passing test or the live check.
- All gates in the Verification Contract pass, or a live-check gap is recorded with its reason.
- A project created before this change still builds and refreshes (AE4).
- No abandoned-attempt code, debug output or scratch files remain in the diff.
