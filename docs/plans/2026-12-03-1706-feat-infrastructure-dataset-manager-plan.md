---
title: UK Infrastructure Dataset Manager - Plan
type: feat
date: 2026-12-03
topic: infrastructure-dataset-manager
artifact_contract: ce-unified-plan/v1
product_contract_source: ce-brainstorm
execution: code
---

# UK Infrastructure Dataset Manager - Plan

## Goal Capsule

- **Objective:** An analyst starting a cross-company or cross-sector infrastructure analysis can find what UK infrastructure companies publish, get the datasets they need into one consistent local database in minutes, and know exactly which version of each dataset the analysis uses.
- **Product authority:** The repository owner, as the lead user of the analysis team this serves. This plan covers the raw working base only. Semantic unification across companies and the asset network analysis are not active scope.
- **Means:** A Python command-line tool with one connector per portal type, DuckDB for tidying and for each project's database, and DVC for the archive, the version pins and the tidy-and-build pipeline (KTD1, KTD2, KTD3).
- **Execution profile:** Greenfield code in an empty repository, built unit by unit in dependency order on one branch and shipped as one pull request.
- **Stop conditions:** Stop and ask if a portal's behaviour contradicts a fact recorded under Dependencies / Assumptions, if DVC cannot express the pipeline in KTD3, or if a requirement can only be met by interpreting what a field means.
- **Finishing the work:** The implementing agent completes every unit and the offline test suite. It asks the repository owner for portal keys when U3 is complete, and the keyed checks in the Verification Contract are run then. Publishing to PyPI happens only when the owner confirms it.
- **Open blockers:** None.

---

## Product Contract

### Summary

A dataset manager for open data published by UK infrastructure companies.
It keeps a searchable catalogue of everything the covered portals publish, and downloads, archives and mechanically tidies the datasets an analyst chooses.
Each analysis project is a git repository with its own database built from one shared archive on the machine, and one small pointer file per dataset recording exactly which version it uses.
A team can push archived originals to a shared location so a colleague can restore versions a portal no longer serves.

### Problem Frame

The team builds detailed asset inventories from the open data of several network companies, then links those assets into a cross-company network, for example which UK Power Networks substations supply which Cadent gas assets.
Every such project stalls at the start.
Someone has to work out which datasets exist, check whether a copy already sits on a machine and which version it is, and reshape it into a workable table.

The inputs arrive as CSV, GeoJSON or Parquet, with different naming and schemas for each company and sector.
Files end up scattered or corrupted, and the work of making them usable is repeated each time new data comes in.
Nobody can see everything the companies publish, so useful datasets are missed.

The dominant costs are version tracking and discovery, not the querying itself.

### Key Decisions

- **Dataset manager with a per-project lock file.** Version tracking and discovery were named as the real costs, and a plain warehouse build leaves both unsolved. (session-settled: user-approved — chosen over a central warehouse build and a load-on-demand library: only this shape addresses version tracking and discovery while still providing one queryable database.) Governs R1, R4, R12, R13.
- **Mechanical tidy-up only.** Stage 1 makes no judgement about what fields mean. (session-settled: user-approved — chosen over loading exactly as published and over adding shared reference keys: tidying removes the repeated per-project reshaping without starting the unification work.) Governs R8, R9, R10, R11.
- **Catalogue everything, load selected.** (session-settled: user-approved — chosen over loading every dataset and over knowing about asset datasets only: full discovery without the storage and refresh cost of large time series.) Governs R1, R4, R5.
- **Each person builds locally.** (session-settled: user-approved — chosen over one shared team copy and a public data release: nothing to host or own.) Governs R4, R15.
- **Dated originals are kept, the database shows one version at a time.** (session-settled: user-approved — chosen over latest-only and over queryable history: reproducibility and change tracing without the complexity of in-database history.) Governs R6, R7, R14.
- **First release is a cross-sector slice.** (session-settled: user-approved — chosen over completing one sector first and over covering every company at once: proves the approach across sectors and portal types early.) Governs R16, R17.
- **One database per project, built from one shared archive.** A refresh or restore for one project can never change the data under another. (session-settled: user-approved — chosen over one shared database with a mismatch warning: projects pinning different versions of the same dataset would otherwise have to take turns.) Governs R12, R19, R20.
- **A version is identified by its content, not its download date.** (session-settled: user-approved — chosen over retrieval date alone: identical data downloaded on different days is the same version, and different data downloaded on the same day is not.) Governs R6, R13, R14.
- **Access follows the analyst's key, not a fixed open-only rule.** Datasets a company shares under agreement are catalogued with the portal's own classification and can be added by anyone whose key has access. (session-settled: user-directed — chosen over listing restricted datasets as not addable: analysts who have been granted access can already download that data with their key.) Governs R3, R4, R16, R18.

- **Versions are pinned by per-dataset pointer files in git, and originals are archived in a shared DVC cache.** This replaces the single lock file and a purpose-built archive. (session-settled: user-directed — chosen over a single lock file with a purpose-built archive: testing showed DVC already provides content-addressed storage, one shared cache per machine, pins that live in git history, and sharing.) Governs R6, R13, R14, R20, R21.
- **Restricted datasets reach the shared location only on explicit request.** (session-settled: user-directed — chosen over pushing everything and over never pushing restricted data: a colleague without access under a sharing agreement must not receive that data by default.) Governs R21.
- **Sharing archived originals between colleagues is in the first release.** (session-settled: user-approved — chosen over keeping sharing deferred: a DVC remote provides it at almost no extra cost once DVC holds the archive.) Governs R21.

<!-- ce-section: work-relationships -->
### How This Work Fits Together

This plan covers the raw working base: catalogue, archive, per-project databases, version pinning and sharing of originals.
The breakdown below is the current understanding, not a committed roadmap.

- Unified data model across companies and sectors: common files, fields and entities.
  - Depends on this plan's database and catalogue.
  - Shares the provenance and published-name records this plan keeps (R3, R9, R10).
  - Still to decide: whether it lives in this repository.
- Asset network analysis: linking assets across companies into a supply network.
  - Depends on this plan for inputs. Can proceed independently of the unified data model, as it does today.
- Coverage of the remaining network companies.
  - Enabled by R17. Can proceed independently, one company at a time.

### Actors

- A1. Analyst: searches the catalogue, adds datasets, queries the database and pins versions for a project.
- A2. Colleague: recreates another analyst's project inputs from a clone of the project's repository.
- A3. Open data portal: the external source of catalogue entries and data. A portal may serve one company or be shared by many.

### Requirements

**Catalogue and discovery**

- R1. The catalogue lists every dataset published on each covered portal, whether or not its data has been added, including other companies' datasets on a shared portal.
- R2. An analyst can search the catalogue by keyword and filter it by company and sector, with company recorded per dataset and shown as unknown where the portal does not make it clear.
- R3. Each catalogue entry shows the dataset's title, description, published field names, licence, access classification in the portal's own terms, format, last-updated date on the portal, and whether it is in the local archive.

**Adding and refreshing data**

- R4. An analyst adds a dataset to a project with one command naming the catalogue entry, provided their key has access to it.
- R5. Adding a dataset on a supported portal type requires no new code.
- R6. Every distinct version downloaded is archived unmodified with its retrieval date and a content checksum, and a refresh never deletes earlier versions.
- R7. Refreshing happens only when an analyst asks for it, for one dataset or for all of a project's datasets.
- R18. A download is archived and loaded only if it succeeds and its row count matches the count the portal reports; otherwise the add or refresh fails naming the dataset and the reason, and leaves the existing table and archive unchanged.

**Consistency of loaded data**

- R8. Each dataset is loaded as its own table and keeps all of its published fields.
- R9. Column names follow one naming style across all tables, and the catalogue records the published name for each renamed column.
- R10. Every row carries the same provenance fields: company, portal, dataset and retrieval date.
- R11. Dates, numbers and geometry are stored as proper types with geometry in one coordinate reference system, but only where every published value converts without loss or ambiguity; otherwise the column stays as published text and the catalogue records that.
- R12. All of a project's datasets are queryable together in one database, including joins across companies and sectors.

**Version pinning**

- R13. An analysis project is a git repository holding one pointer file per dataset it uses, recording the retrieval date and content checksum of the version used.
- R14. Given a project's pointer files, the tool rebuilds the project's database to those exact versions, matching on checksum from the machine's archive, the team's shared location or a fresh download, and otherwise fails naming the datasets it could not restore and leaves the existing database unchanged.
- R19. Each project has its own database, so adding, refreshing or restoring in one project never changes another project's tables.
- R20. All projects on a machine draw from one shared archive, so a version is downloaded and stored once.
- R21. An analyst can push a project's archived originals to a shared location the team configures, and a restore on another machine uses that location. Originals of datasets a portal classifies as restricted are pushed only when the analyst explicitly asks.

**Operation and coverage**

- R15. A new user gets a working database from a fresh clone on their own machine, with no hosted service.
- R16. The first release covers UK Power Networks, SP Energy Networks, Cadent and Anglian Water, with a default set of openly accessible asset and network datasets for each.
- R17. Covering another company whose portal type is already supported requires configuration only.

### Key Flows

```mermaid
flowchart TB
  P[Open data portals] --> C[Catalogue of all datasets]
  C -->|analyst adds a dataset| V{Download complete and row count matches?}
  V -->|no| X[Fail and name the dataset]
  V -->|yes| O[Shared archive: original with date and checksum]
  O --> T[Mechanical tidy-up]
  T --> D[Project database]
  D --> L[Pointer file per dataset: date, checksum]
  L -->|restore by checksum| O
  O <-->|push and pull| S[Team shared location]
```

- F1. Discover and add a dataset
  - **Trigger:** An analyst needs data they do not yet have.
  - **Actors:** A1, A3
  - **Steps:** The analyst searches the catalogue, reads the entry, and adds the dataset to a project. The tool downloads and validates it, archives the original, tidies it and loads it.
  - **Outcome:** The dataset is a table in the project's database beside everything else that project uses.
  - **Covered by:** R1, R2, R3, R4, R6, R8, R9, R10, R11, R12, R18
- F2. Refresh
  - **Trigger:** An analyst wants the latest published version.
  - **Actors:** A1, A3
  - **Steps:** The analyst refreshes one dataset or all of a project's datasets. A changed version is archived beside the old ones, and the project's database and pointer file move to it.
  - **Outcome:** The project is current, earlier versions remain restorable, and other projects are untouched.
  - **Covered by:** R6, R7, R18, R19
- F3. Pin and restore project inputs
  - **Trigger:** An analyst resumes a project, or a colleague picks it up.
  - **Actors:** A1, A2
  - **Steps:** The analyst or colleague restores from the project's pointer files. The tool takes each version from the machine's archive or the team's shared location, or downloads it and checks the checksum.
  - **Outcome:** The project's database holds the pinned versions, or the tool reports which ones are unavailable.
  - **Covered by:** R13, R14, R20, R21

### Acceptance Examples

- AE1. **Covers R1, R3.** Given a covered portal publishes a half-hourly power flow dataset that nobody has added, when an analyst searches for it, then the entry appears with its fields, licence and access classification and is marked as not in the local archive.
- AE2. **Covers R6, R14, R19.** Given a dataset was added in October and a changed version was fetched in December for another project, when the project whose pointer file pins the October version is restored on the same machine, then its table holds the October data and the other project still holds the December data.
- AE3. **Covers R14.** Given a colleague's machine has no archived copy of the pinned version, no shared location holds it and the portal now serves different data, when they restore the project, then the restore fails and names the dataset, and no table is silently built from the newer data.
- AE4. **Covers R9.** Given a published column named `Primary Substation Name`, when the dataset is added, then the table has a column in the common naming style and the catalogue shows the published name it came from.
- AE5. **Covers R8, R12.** Given UK Power Networks and SP Energy Networks substation datasets are both added to a project, when an analyst queries its database, then they are two separate tables with their own fields, and a single query can join either to a Cadent table by location.
- AE6. **Covers R5, R17.** Given a company not in the first release publishes on a portal type already supported, when it is added through configuration, then its datasets appear in the catalogue and can be added without new code.
- AE7. **Covers R13, R14.** Given a colleague has no archived copy but the portal still serves data with the pinned checksum, when they restore the project, then the restore succeeds even though their retrieval date differs.
- AE8. **Covers R6.** Given a dataset has not changed on the portal, when an analyst refreshes it, then no new version is archived and the pointer file is unchanged.
- AE9. **Covers R18.** Given a dataset whose catalogue entry reports 72,750 records and an analyst whose key is missing, when the portal returns a successful but empty file, then the add fails naming the dataset and the missing key, and nothing is archived.
- AE10. **Covers R3, R4.** Given a Cadent dataset classified as Shared, when an analyst whose key has been granted access adds it, then it loads like any other dataset; when an analyst without access tries, the add fails naming the dataset.
- AE12. **Covers R21.** Given an analyst pushed a project's originals to the team's shared location and the portal has since changed the dataset, when a colleague with an empty archive restores the project, then the pinned version comes from the shared location and the restore succeeds.
- AE13. **Covers R21.** Given a project holding one open dataset and one Cadent dataset classified as Shared, when the analyst pushes without asking for restricted data, then only the open original is uploaded, and a colleague's restore names the Shared dataset as needing their own key.
- AE11. **Covers R11.** Given an asset identifier column whose values have leading zeros, when the dataset is added, then the column stays as text and the values are unchanged.

### Success Criteria

- Starting a new analysis, an analyst goes from "which data do I need" to querying it in the database within minutes, without writing dataset-specific loading code.
- For any table in a project's database, an analyst can say which company published it, when it was retrieved and which published dataset it came from.
- The asset network analysis can start from this database without first reshaping files.

### Scope Boundaries

**Deferred for later**

- Scheduled refreshes, and alerts when a company changes a dataset.
- A shared team copy or a public release of the database.
- Querying past versions of a dataset inside the database.
- Default datasets for companies beyond the four in R16.
- Pointing an analyst at the newer period of a Stream dataset. New periods appear as new catalogue entries, found by searching.
- Creating geometry from coordinates published as plain columns.

**Outside this work**

- Deciding that fields or records from different companies mean the same thing, merging companies' datasets into common tables, or attaching derived reference keys such as licence area.
- The asset network analysis and any other analysis built on the database.
- Data that needs a paid licence, and obtaining access agreements on an analyst's behalf.
- Reports, PDFs and spreadsheets published outside the open data portals.

### Dependencies / Assumptions

- The tooling follows modern Python data engineering practice. No other technology constraint was set.
- Data in scope is whatever the analyst's own key can reach on a covered portal. Each analyst supplies their keys.
- Every analysis project is a git repository. The pin for a dataset version takes effect for colleagues once its pointer file is committed.
- Checked on 2026-12-03: UK Power Networks, SP Energy Networks and Cadent all publish through Opendatasoft, and Anglian Water publishes through the Stream water-sector hub on ArcGIS Hub. Each catalogue can be listed without a key.
- Checked on 2026-12-03: most datasets on the three Opendatasoft portals return a successful but empty response without a key, so a key per portal is needed in practice.
- Checked on 2026-12-03: Anglian Water publishes no pipe, main, pumping station or treatment works inventory. Its default set in R16 is company boundaries, sewerage catchments and storm overflow locations.
- The Stream hub holds about 300 datasets from about 20 water companies, identified by publishing account and title and not by a company field.
- Assumption, unverified: portals serve only the latest version of a dataset, so a past version is restorable only from an archive.
- Assumption, unverified: registering on each portal issues a key without manual approval. If not, the first run for a new user takes longer than minutes.
- Portal interfaces and dataset identifiers change without notice. Breakage on the portal side is expected and is reported under R18.

### Outstanding Questions

**Deferred to Implementation**

- Which datasets form the default set for each electricity and gas company in R16? U11 selects them from the live catalogue by the rule in KTD12.
- What export limits apply to an authenticated key on very large datasets, such as a 41.9 million row power flow dataset? No key was available during planning. U6 streams downloads to disk, and the keyed checks in the Verification Contract cover a multi-million row dataset.
- Does a key sent in the `Authorization` header unlock datasets that return empty without one? A bogus key was rejected with 401, so the header is read. A real key is checked in the Verification Contract.

---

## Planning Contract

Product Contract preservation: changed with the user's confirmation. R13, R14 and R20 now describe per-dataset pointer files and a shared archive in place of a single lock file, R21, AE12 and AE13 add sharing of originals with restricted datasets pushed only on request, and projects are required to be git repositories.

### Key Technical Decisions

- KTD1. **DuckDB 2.0 with the spatial extension is the engine for tidying and for each project's database.** Dataframe libraries are not used on the data path: Polars infers types from the first rows and turns zero-padded codes into integers, which R11 forbids. DuckDB reads GeoParquet, GeoJSON and CSV directly, carries the coordinate reference system in the column type, and one file per project satisfies R12 and R19. The DuckDB version is pinned, because the file format changed between 1.x and 2.0.
- KTD2. **DVC holds the archive and the version pins.** (session-settled: user-directed — chosen over a purpose-built archive and lock file: hands-on tests against the live UKPN portal showed DVC covers storage, pinning, the shared cache and sharing.) DVC does the download wherever the data is one URL, which is every Opendatasoft export: the tool runs `dvc import-url` against a DVC remote named for the portal, so the pointer file records the source address. (session-settled: user-directed — chosen over the tool downloading everything and running `dvc add`: DVC should handle downloading where it can.) Tests against the live UKPN portal set four rules:
  - `dvc update` never detects a change, because the exports send no `ETag`. Refresh and restore re-import with `dvc import-url --force`.
  - `import-url` archives whatever arrives, including the six-byte file a portal returns without a key. The tool validates after the import (KTD7) and on failure restores the previous pointer file, deletes the new file and removes its object from the cache.
  - DVC drops the query string from the address, so export parameters such as `epsg=27700` cannot be sent. Originals are imported as the portal publishes them by default.
  - A paged ArcGIS feature service is not one URL. For those the tool downloads the pages itself and runs `dvc add` (KTD6).
 Instantiates the pointer-file Key Decision. Governs R6, R13, R14, R20, R21.
  - The archive (R20) is one DVC cache per machine, set in each project's git-ignored local DVC config, with link type `reflink,hardlink,copy`.
  - The pin (R13) is the `.dvc` pointer file beside each original. Its `md5` is the content checksum, and its `meta` block records portal, dataset, company, format, source reference system, retrieval date, record count, portal update stamp, licence, access classification and tool version.
  - The team's shared location (R21) is a DVC remote.
- KTD3. **Tidy and build run as a DVC pipeline, driven only through the tool's commands.** (session-settled: user-approved — chosen over the tool running tidy and build directly: DVC already tracks which datasets changed and reruns only those.) One tidy stage per dataset is generated with `foreach` from the dataset map in `infradb.yaml`, and one build stage creates the database. Tests during planning found four rules the pipeline must follow:
  - The build stage declares the dataset map as a parameter dependency, so removing a dataset rebuilds the database without it.
  - The build stage declares no output. A DuckDB file is not byte-identical between builds, so declaring it would change `dvc.lock` on every rebuild. The build command runs `dvc repro` for the tidy stages and then always forces the build stage alone with `dvc repro --force --single-item build`. DVC compares the stage with `dvc.lock`, which travels with git, so after a checkout or pull it would otherwise skip the build and leave the previous versions in the database.
  - The tidied Parquet files stay in the DVC cache. Marking them uncached did not keep them out of the run cache, so the storage cost is accepted and a fresh clone reuses them without re-tidying.
  - A fresh clone must run `dvc checkout` before `dvc repro`, which otherwise fails on missing originals. Checkout, pull and push name the `data/raw` pointer files, because `push` uploads only originals and an untargeted checkout fails on tidied files the remote does not hold.
  - Each tidy stage declares its dataset's entry in `infradb.yaml` as a parameter dependency. The entry carries the provenance values, so the run cache cannot hand one project a tidied file stamped with another project's retrieval date.
- KTD4. **DVC is called through its command line from one module.** The Python API that can add, push and reproduce is undocumented, so the command line is the stable contract. `src/infradb/dvc.py` is the only place that runs it.
- KTD17. **The tool is published to PyPI as `infradb`, and only after the repository owner confirms each release.** A new user starts with `uvx infradb init <dir>`. The name was free on PyPI on 2026-12-03. The release workflow builds on a version tag and waits for manual approval before uploading.
- KTD5. **Each analysis project depends on the tool through its own `pyproject.toml` and `uv.lock`.** This pins the tidy rules a project was built with and puts `infradb` on the path for the pipeline's stage commands. Tidy stages depend on `uv.lock`, so upgrading the tool re-tidies the project's datasets.
  - The project template depends on the PyPI release of `infradb` that ran `infradb init`, with the exact version held in `uv.lock`. `infradb init --tool-source <path-or-url>` overrides it for development, for the test suite and for use before the first release.
  - `infradb init` is the only command run from a standalone install. Every other project command is run as `uv run infradb ...` inside the project, so the commands and the pipeline stages use the same locked tool and DVC versions.
- KTD6. **One format is downloaded per dataset, chosen by a preference order that starts Parquet, shapefile, GeoJSON, CSV.** (session-settled: user-directed — chosen over CSV or GeoJSON first: Parquet was 20.6 MB against 50 MB, loaded in under a second against 2 to 4 s, and arrived with typed columns and typed geometry.) Opendatasoft Parquet arrives in longitude and latitude, and the tidy step transforms it. On UKPN's local authorities dataset DuckDB's transform matched the portal's own EPSG:27700 export to the millimetre. The order is a list per portal type in `portals.yaml`, set from tests and open to change: a format is added by giving the tidy step a reader for it and placing it in the list. On an open Cadent dataset, shapefile matched Parquet for size but dropped the point column, and FlatGeobuf ignored the requested reference system. ArcGIS feature services offer no Parquet and are not a single URL, so the tool queries them as GeoJSON with `outSR=27700` in pages ordered by object ID, and the tool writes the pages to one newline-delimited GeoJSON file. That file is the archived original for those datasets.
- KTD7. **A download is accepted only when its row count equals the count read from the portal immediately before the download.** One retry covers a dataset that changes mid-download. A failure leaves the project and the archive as they were (R18): a DVC import is undone as KTD2 describes, and a feature-service download is assembled in a temporary location and moved into place only after it passes. An empty or header-only response from an Opendatasoft portal is reported as a missing or unauthorised key.
- KTD8. **Refresh compares content, with a cheap check first.** If the portal's processing stamp (`data_processed` on Opendatasoft, `dataLastEditDate` on ArcGIS) equals the last one seen for the pinned checksum, nothing is downloaded. The last-seen stamp is kept in the machine's archive table (KTD11), with the pointer file's stamp as the fallback. Otherwise the tool downloads, and if the checksum equals the pinned one it updates the last-seen stamp and leaves the pointer file untouched (AE8).
- KTD9. **Tidying follows fixed mechanical rules, and every decision is written to a schema file beside the tidied data.**
  - Column names become lower-case ASCII snake case with leading underscores removed. A collision gets a numeric suffix in published column order.
  - Provenance columns are `_company`, `_portal`, `_dataset` and `_retrieved`. The leading underscore cannot collide with a published column.
  - Types that arrive in Parquet are kept. Text from CSV is converted to a date or number only when every value converts and converts back to the same text.
  - Geometry is stored as `GEOMETRY('EPSG:27700')`. The source reference system is read from the pointer file's `meta` block and never inferred from the file, because the assembled feature-service file of KTD6 carries no reference-system tag. A transform runs, with `geometry_always_xy` set, only when the source is not EPSG:27700.
  - Published names reach DuckDB only as quoted identifiers or bound parameters. Dataset identifiers and table names, including `--as` values, are validated against a restricted character set before they are used in a path, in `infradb.yaml` or in a stage command.
  - `data/tidy/<table>.schema.json` records each published name, new name, published type, stored type and the reason a column stayed as text. It is tracked in git, so a refresh shows schema drift as a diff. The catalogue reads published names from here to satisfy R9.
- KTD10. **Validation is plain DuckDB SQL with pydantic result models, behind one `checks` module.** Seven validation libraries were run against DuckDB 2.0.1. None covered the lossless-conversion, nothing-lost or drift checks, and only plain SQL and dbt handled a geometry column with a reference system. The module boundary lets the later unified-model work add a schema library.
- KTD11. **The catalogue is one DuckDB file per machine, refreshed by its own command.** Refreshing data (R7) never refreshes the catalogue. Each portal's listing is replaced only when its fetch succeeds, the age of each portal's listing is shown, and a dataset that disappears from a portal is kept and marked as removed. Search is a case-insensitive match over title, description, keywords and field names. A second table records every version archived on the machine, which answers "in the local archive" for R3.
- KTD12. **Portals, companies and default sets are configuration.** `src/infradb/portals.yaml` names each portal, its connector type, its base address, and how a company and sector are assigned. `src/infradb/defaults.yaml` lists the default datasets for R16. A default must be openly licensed, describe assets or network geography, and not duplicate another default. For Cadent this means the national pipe dataset and never the per-local-authority copies.
  - On a single-company portal the company comes from the configuration.
  - Each company's sector is set in the configuration: electricity for UK Power Networks and SP Energy Networks, gas for Cadent, water for every company on the Stream hub.
  - On the Stream hub the company is matched from the item's `source` and `accessInformation` fields against configured patterns, and is `unknown` when nothing matches.
  - The access classification uses the portal's own terms. Cadent publishes no single field for it, so the connector computes `Open` or `Shared` from the licence and theme. Portals that publish no classification show `not classified by portal`.
- KTD13. **Keys are stored once per machine, in DVC's user-level config, outside every repository.** `infradb keys set <portal>` writes the portal's DVC remote there with the key as a custom `Authorization: Apikey` header, and sets the file to owner-only permissions, which DVC does not do itself. DVC uses it for imports and the tool reads the same entry for its own portal requests, so there is one store. Keys are never put in a URL, so they cannot reach logs, pointer files or recorded test fixtures. A test with a bogus key confirmed the header is sent from this config.
- KTD14. **The project database is a disposable build output.** It is built to a temporary file and moved into place, is git-ignored, and is replaced on every build. Analysts keep their own tables in a separate database file and attach the project database read-only. Each build writes an `_infradb_tables` table listing every table's company, portal, dataset, retrieval date, checksum and record count.
- KTD15. **Restore is all or nothing.** The tool looks for every pinned original in the machine cache, then the DVC remote, then a fresh download by the method that first fetched it, whose checksum must equal the pin. A re-import in a fresh clone reproduced the pinned checksum in testing. If any is unavailable it names them all and builds nothing (R14).
- KTD16. **Supporting stack:** uv with a committed lock file, Python 3.13, Typer for the command line, httpx with tenacity for requests, pydantic for settings and records, platformdirs for machine locations, ruff, pyrefly, and pytest with pytest-recording and respx.

### High-Level Technical Design

```mermaid
flowchart TB
  subgraph Machine
    CAT[Catalogue database]
    CACHE[DVC cache: the shared archive]
    KEYS[Keys file]
  end
  subgraph Project repository
    MAN[infradb.yaml: dataset map]
    PTR[data/raw: originals and pointer files]
    TIDY[data/tidy: Parquet and schema files]
    DB[project.duckdb]
  end
  PORTAL[Portal connectors] -->|catalogue refresh| CAT
  PORTAL -->|dvc import-url, then validate| PTR
  PTR -->|archived by DVC| CACHE
  MAN --> PIPE[DVC pipeline]
  PTR --> PIPE
  PIPE -->|tidy stage per dataset| TIDY
  PIPE -->|build stage| DB
  CACHE <-->|dvc push and pull| REMOTE[Team DVC remote]
```

Commands and what they change:

| Command | Effect |
|---|---|
| `infradb catalogue refresh [--portal]` | Refetches portal listings into the machine catalogue |
| `infradb search` / `infradb show` | Reads the catalogue (R2, R3) |
| `infradb init <dir>` | Creates a project repository wired to the shared cache |
| `infradb add <portal>/<dataset>` / `--defaults <company>` | Downloads, validates, archives, tidies and builds (F1) |
| `infradb build` | Restores originals from the cache and reruns the pipeline to rebuild the database |
| `infradb tidy <table>` | Tidies one original. Run by the pipeline's tidy stages, not by analysts |
| `infradb refresh [<table>]` | Fetches changed versions for one or all datasets (F2) |
| `infradb remove <table>` | Drops a dataset from the project and its database |
| `infradb status` | Lists each table's pinned version, uncommitted pins and missing originals |
| `infradb restore` | Rebuilds the database from the pointer files (F3) |
| `infradb remote set` / `infradb push [--include-restricted]` | Configures and fills the team's shared location (R21) |
| `infradb keys set <portal>` | Stores a key in DVC's user-level config on the machine |

### Output Structure

The tool's repository:

```text
pyproject.toml
uv.lock
README.md
.github/workflows/ci.yml
.github/workflows/release.yml
src/infradb/
  cli.py
  settings.py
  portals.yaml
  defaults.yaml
  connectors/
    base.py
    opendatasoft.py
    arcgis_hub.py
  catalogue.py
  fetch.py
  dvc.py
  tidy.py
  checks.py
  project.py
  restore.py
  templates/
tests/
  cassettes/
  fixtures/
```

An analysis project created by `infradb init`:

```text
pyproject.toml
uv.lock
infradb.yaml
dvc.yaml
dvc.lock
data/raw/<portal>/<dataset>.<ext>
data/raw/<portal>/<dataset>.<ext>.dvc
data/tidy/<table>.parquet
data/tidy/<table>.schema.json
project.duckdb
```

### Risks and Dependencies

- **Keyed behaviour is unverified.** No portal key was available during planning. The offline suite cannot prove that a key unlocks restricted datasets or that very large exports complete. The keyed checks in the Verification Contract cover this.
- **Stream originals may not be byte-stable.** Opendatasoft exports were byte-identical across repeated downloads for CSV, Parquet, GeoJSON and JSON. The assembled feature-service file in KTD6 has not been tested. If it varies between downloads, restoring a Stream dataset by fresh download will fail the checksum, and the cache or the DVC remote becomes the only restore path. U4 tests this and records the result in the README.
- **Portal change.** Portal interfaces change without notice. Connectors fail with the dataset and the reason (R18), and recorded fixtures are re-recorded when a portal changes.
- **Version pins.** DVC is pinned to the 3.x line and DuckDB to 2.0.x in both the tool and each project's lock file.
- **Windows.** Replacing the database file fails while another process has it open. The build reports this plainly and leaves the old database in place.
- **Daily request limits.** Anonymous limits are 10,000 requests for UKPN, 5,000 for SPEN and 500 for Cadent. A catalogue refresh uses at most seven requests per portal.

### Sources

- Opendatasoft Explore API v2.1 on `ukpowernetworks.opendatasoft.com`, `spenergynetworks.opendatasoft.com` and `cadentgas.opendatasoft.com`: `/catalog/datasets` for listings (100 per page), `/catalog/datasets/<id>/exports/<format>` for data. `/catalog/exports/json` omits the visibility fields and is not used.
- ArcGIS Hub on `www.streamwaterdata.co.uk`: `/api/search/v1/collections/dataset/items` for listings, which requires a `sortBy` parameter, and each item's feature service for data and record counts.
- DVC 3.67.1 and DuckDB 2.0.1, as tested during planning.

---

## Implementation Units

| Unit | Title | Key files | Depends on |
|---|---|---|---|
| U1 | Repository scaffold and tooling | `pyproject.toml`, `src/infradb/cli.py`, `.github/workflows/ci.yml` | none |
| U2 | Machine settings, portal registry and keys | `src/infradb/settings.py`, `src/infradb/portals.yaml` | U1 |
| U3 | Opendatasoft connector | `src/infradb/connectors/opendatasoft.py` | U2 |
| U4 | ArcGIS Hub connector | `src/infradb/connectors/arcgis_hub.py` | U3 |
| U5 | Catalogue store, search and show | `src/infradb/catalogue.py` | U3, U4 |
| U6 | Download, validation and archiving | `src/infradb/fetch.py`, `src/infradb/dvc.py`, `src/infradb/checks.py` | U3, U5 |
| U7 | Tidy step and checks | `src/infradb/tidy.py`, `src/infradb/checks.py` | U6 |
| U8 | Project creation, pipeline and database build | `src/infradb/project.py`, `src/infradb/templates/` | U6, U7 |
| U9 | Add, refresh, remove and status commands | `src/infradb/cli.py`, `src/infradb/project.py` | U5, U8 |
| U10 | Restore and sharing | `src/infradb/restore.py` | U9 |
| U11 | First-release coverage, defaults and documentation | `src/infradb/defaults.yaml`, `README.md` | U4, U10 |

### U1. Repository scaffold and tooling

- **Goal:** A buildable, linted, type-checked, tested Python package with an `infradb` command that prints help.
- **Requirements:** R15
- **Dependencies:** None
- **Files:** `pyproject.toml`, `uv.lock`, `.gitignore`, `README.md`, `.github/workflows/ci.yml`, `src/infradb/__init__.py`, `src/infradb/cli.py`, `tests/test_cli.py`
- **Approach:** Use the `src` layout with the stack in KTD16 and the pins in Risks and Dependencies. CI runs the commands in the Verification Contract with `uv sync --locked`. Register a `live` pytest marker that is deselected by default.
- **Test scenarios:**
  - `infradb --help` exits 0 and lists the command groups in the High-Level Technical Design.
  - `infradb --version` prints the package version.
- **Verification:** The four Verification Contract commands pass locally and in CI.

### U2. Machine settings, portal registry and keys

- **Goal:** One place that resolves machine locations, the portal registry and each portal's key.
- **Requirements:** R17, R20
- **Dependencies:** U1
- **Files:** `src/infradb/settings.py`, `src/infradb/portals.yaml`, `tests/test_settings.py`
- **Approach:** Machine locations come from platformdirs and can be moved with `INFRADB_HOME`. The registry and key lookup follow KTD12 and KTD13. `infradb keys set <portal>` prompts without echo. Tests point DVC's user-level config at a temporary directory. A user-level `portals.yaml` in the configuration directory extends the packaged one, which is how R17 is met without a code change.
- **Test scenarios:**
  - With `INFRADB_HOME` set, the catalogue, cache and keys paths all sit under it.
  - `keys set` writes the portal's remote and header to DVC's user-level config and nothing to any repository.
  - The config file has owner-only permissions on POSIX after `keys set`.
  - A portal with no key stored reads as anonymous.
  - A user-level registry entry for a new Opendatasoft portal is listed beside the packaged ones. Covers AE6.
  - A registry entry with an unknown connector type fails naming the entry.
  - A key never appears in any log line or exception message.
- **Verification:** Settings tests pass, and `infradb keys set ukpn` followed by a settings read returns the key.

### U3. Opendatasoft connector

- **Goal:** List a portal's full catalogue and download one dataset in the preferred format.
- **Requirements:** R1, R3, R5, R18
- **Dependencies:** U2
- **Files:** `src/infradb/connectors/base.py`, `src/infradb/connectors/opendatasoft.py`, `tests/connectors/test_opendatasoft.py`, `tests/cassettes/`
- **Approach:** `base.py` defines the connector protocol: list catalogue entries, read one dataset's current record count and processing stamp, list its formats, and and fetch the data. The Opendatasoft connector pages `/catalog/datasets`, chooses the format by KTD6, returns the export address for DVC to import (KTD2) and sends the key on its own requests by KTD13. Requests retry on timeouts and 5xx with tenacity. A 429 fails with the reset time from the `X-RateLimit-Reset` header. Cassettes are recorded anonymously with the `Authorization` header filtered out.
- **Test scenarios:**
  - Listing UKPN from a cassette returns every dataset with title, description, field names, licence, record count, processing stamp and anonymous visibility.
  - A Cadent dataset with the Data Sharing Agreement licence is classified `Shared`, and an Open Government Licence one is `Open`.
  - A UKPN dataset has the classification `not classified by portal`.
  - A dataset offering Parquet yields the Parquet export address with no query string.
  - A dataset whose format list lacks Parquet falls back through the configured order.
  - Changing the order in the portal registry changes the format requested.
  - A 401 response fails with a message naming the portal and the key.
  - A 429 response fails with the reset time.
- **Verification:** Connector tests pass from cassettes with no network access. Before U6 starts, the implementing agent asks the repository owner to add a key for each Opendatasoft portal, and the first keyed check in the Verification Contract is run. If it fails, work stops until the key mechanism in KTD13 is corrected.

### U4. ArcGIS Hub connector

- **Goal:** List the Stream hub's catalogue and download a feature service layer or a CSV item.
- **Requirements:** R1, R3, R5, R16
- **Dependencies:** U3
- **Files:** `src/infradb/connectors/arcgis_hub.py`, `tests/connectors/test_arcgis_hub.py`, `tests/cassettes/`
- **Approach:** Implement the protocol from U3 against the hub's search API and each item's feature service, following KTD6 for the download and KTD12 for the company. An item with several layers becomes one catalogue entry per layer, identified as `<item>/<layer>`. Record count and edit stamp come from the layer. File geodatabase items are catalogued and marked as an unsupported format. Run the assembled download twice against a live Anglian Water layer and record in the README whether the two files are byte-identical.
- **Test scenarios:**
  - Listing from a cassette returns every item across pages.
  - An item whose `source` matches the Anglian Water pattern has company `Anglian Water`, and one matching no pattern has `unknown`.
  - A two-layer feature service yields two catalogue entries.
  - A layer larger than one page is downloaded in object-ID order with every feature present once.
  - A CSV item is downloaded as published.
  - Adding a file geodatabase item fails naming the item and the unsupported format.
- **Verification:** Connector tests pass from cassettes, and the byte-stability result is written down.

### U5. Catalogue store, search and show

- **Goal:** A machine-wide catalogue an analyst can refresh, search and read.
- **Requirements:** R1, R2, R3
- **Dependencies:** U3, U4
- **Files:** `src/infradb/catalogue.py`, `src/infradb/cli.py`, `tests/test_catalogue.py`
- **Approach:** Implement KTD11. `infradb search <words> [--company] [--sector] [--portal]` prints a table. `infradb show <portal>/<dataset>` prints the full entry of R3, with the published and stored column names when the dataset has been tidied on this machine. Both accept `--json`.
- **Test scenarios:**
  - After a refresh, a dataset nobody has added is found by a word in its title and shown as not in the archive. Covers AE1.
  - A word that appears only in a field name finds the dataset.
  - `--company` and `--sector` narrow the results, and a Stream item with no matched company is listed under `unknown`.
  - A refresh in which one portal fails keeps that portal's earlier entries and reports the failure and the age of the listing.
  - A dataset missing from a later listing remains, marked as removed from the portal.
  - `show` on an archived dataset says it is in the archive and gives the retrieval dates.
  - `search` before any refresh says the catalogue is empty and names the refresh command.
- **Verification:** Catalogue tests pass using connector cassettes.

### U6. Download, validation and archiving

- **Goal:** Turn a catalogue entry into a validated original in a project, tracked by DVC, or fail without changing anything.
- **Requirements:** R6, R18, R20
- **Dependencies:** U3, U5
- **Files:** `src/infradb/fetch.py`, `src/infradb/dvc.py`, `src/infradb/checks.py`, `tests/test_fetch.py`, `tests/test_dvc.py`
- **Approach:** `fetch.py` implements KTD7. This unit creates `checks.py` with the row-count check, and U7 extends it. `dvc.py` implements KTD4 and wraps `init`, `import-url`, `add`, `checkout`, `repro`, `push`, `pull`, `status` and the cache and remote settings. An Opendatasoft dataset is imported by DVC to `data/raw/<portal>/<dataset>.<ext>` and a feature-service dataset is downloaded by the connector and added, as KTD2 sets out. After a file passes, the `meta` block from KTD2 is written to its pointer file and the version is recorded in the catalogue's archive table. Tests run real DVC in temporary git repositories against a local HTTP server.
- **Test scenarios:**
  - A valid download ends as a raw file, a pointer file with the full `meta` block, and one object in the shared cache.
  - A header-only CSV for a dataset reporting 72,750 records fails naming the dataset and the missing key, and afterwards no raw file, pointer file or cache object for it exists. Covers AE9.
  - A failed re-import over an existing dataset leaves the earlier pointer file and raw file in place.
  - The pointer file of an imported dataset records the source address and keeps its `meta` block after a forced re-import.
  - A row count that differs once and then matches on retry is accepted.
  - A row count that differs twice fails naming both counts.
  - A feature-service download dropped mid-way leaves no partial file in the project.
  - Two projects adding the same bytes share one cache object. Covers R20.
  - A DVC command that exits non-zero raises an error carrying its output.
- **Verification:** Fetch and DVC tests pass, including the two-project cache test.

### U7. Tidy step and checks

- **Goal:** Turn one original into a tidied Parquet file and its schema file by the rules in KTD9, and prove nothing was lost.
- **Requirements:** R8, R9, R10, R11
- **Dependencies:** U6
- **Files:** `src/infradb/tidy.py`, `src/infradb/checks.py`, `src/infradb/cli.py`, `tests/test_tidy.py`, `tests/test_checks.py`, `tests/fixtures/`
- **Approach:** `infradb tidy <table>` is the command the pipeline's tidy stage runs. It reads the original with DuckDB by format, applies KTD9 and writes both outputs. CSV is read as all text with the Opendatasoft semicolon delimiter and a raised `max_line_size`. `checks.py` adds the checks of KTD10: equal row counts, every published column present, provenance columns non-null, geometry in EPSG:27700, and the lossless conversion test. A failed check fails the stage and writes no output. Use `fetchall`, since DuckDB 2.0 raises on a second query after `fetchone`.
- **Test scenarios:**
  - `Primary Substation Name` becomes `primary_substation_name`, and the schema file records the published name. Covers AE4.
  - Two published columns that normalise to the same name get distinct names, both recorded.
  - A published column named `_portal` does not collide with the provenance column.
  - A CSV column of zero-padded identifiers stays text with values unchanged. Covers AE11.
  - A CSV date column with one invalid value stays text, and the schema file records the reason.
  - A CSV column of clean ISO dates becomes a date.
  - A Parquet original in longitude and latitude is transformed to EPSG:27700 with the expected easting and northing for a known point.
  - A GeoJSON original recorded as longitude and latitude is transformed to EPSG:27700 with the expected easting and northing for a known point.
  - A newline-delimited GeoJSON original recorded as EPSG:27700 keeps its coordinates unchanged for the same known point.
  - A published column name containing a double quote and a semicolon is tidied without error.
  - A CSV with a geometry cell longer than 2 MB is read.
  - Every output row has all four provenance columns filled.
  - An original with zero rows tidies to an empty table with the right columns.
- **Verification:** Tidy and checks tests pass on Parquet, GeoJSON, newline-delimited GeoJSON and CSV fixtures.

### U8. Project creation, pipeline and database build

- **Goal:** `infradb init` creates a working project, and the pipeline turns its originals into one database.
- **Requirements:** R12, R13, R15, R19, R20
- **Dependencies:** U6, U7
- **Files:** `src/infradb/project.py`, `src/infradb/templates/dvc.yaml`, `src/infradb/templates/gitignore`, `src/infradb/templates/pyproject.toml`, `src/infradb/cli.py`, `tests/test_project.py`
- **Approach:** `init` creates the directory, runs `git init` when needed, runs `dvc init`, points DVC at the shared cache in local config, turns on DVC autostage, and writes the templates and an empty `infradb.yaml`. The pipeline template and the build follow KTD3, KTD5 and KTD14. `infradb.yaml` maps each table name to its raw path and catalogue identity. The default table name is `<portal>__<dataset>` in snake case with a repeated portal prefix removed, and `--as` overrides it. `infradb build` follows the checkout and force rules of KTD3. Project commands fail naming both versions when the running `infradb` differs from the one in the project's `uv.lock`.
- **Test scenarios:**
  - `init` in an empty directory yields a git repository with DVC configured and a build that succeeds with no tables.
  - `init` inside an existing git repository does not reinitialise it.
  - With two datasets in the map, the database holds two tables plus `_infradb_tables`, and one query joins them. Covers AE5.
  - Changing one original re-tidies only that dataset.
  - Removing a dataset from the map rebuilds the database without its table.
  - A build with a missing database file recreates it even when no dependency changed.
  - After checking out a commit with different pointer files and `dvc.lock`, a build replaces the database with that commit's versions.
  - Two projects that add the same bytes on different days each show their own retrieval date in `_retrieved`.
  - A project command run from an `infradb` version other than the locked one fails naming both versions.
  - A second build with nothing changed leaves `dvc.lock` unmodified.
  - A failed tidy check leaves the previous database in place.
  - Two projects pinning different versions of one dataset each hold their own version after both build. Covers AE2.
  - `ukpn-local-authorities` on portal `ukpn` gets the table name `ukpn__local_authorities`.
- **Verification:** Project tests pass, and a manual `init`, add and query round trip works in a scratch directory.

### U9. Add, refresh, remove and status commands

- **Goal:** The analyst-facing commands for F1 and F2.
- **Requirements:** R4, R5, R6, R7, R18, R19
- **Dependencies:** U5, U8
- **Files:** `src/infradb/cli.py`, `src/infradb/project.py`, `tests/test_commands.py`
- **Approach:** `add` resolves the catalogue entry, runs fetch and archive from U6, adds the table to the map and builds. `refresh` follows KTD8 for one table or all. If the build fails after a new original is in place, the command restores the previous pointer file and map and checks the old original out again. `remove` deletes the map entry, pointer file, raw file, tidied file and schema file, then builds. `status` reads pointer files, git state and the cache. No command commits. Each ends by listing the files to commit.
- **Test scenarios:**
  - `add ukpn/<dataset>` from an empty project ends with a queryable table. Covers F1.
  - `add` of an identifier not in the catalogue fails and suggests a catalogue refresh.
  - `add` of a dataset already in the project fails and names `refresh`.
  - `add` of a `Shared` dataset without access fails naming the dataset, and with access it loads. Covers AE10.
  - `refresh` when the portal stamp is unchanged makes no download request.
  - `refresh` when the stamp changed but the bytes did not leaves the pointer file unchanged. Covers AE8.
  - `refresh` with changed data updates the pointer file and the table, and the earlier version stays in the cache. Covers F2.
  - `refresh` whose new version fails a tidy check leaves the pointer file, map and table as they were.
  - `refresh` with no table name processes every dataset and reports each outcome.
  - `remove` drops the table and leaves no pointer or tidied file behind.
  - `status` flags a pointer file with uncommitted changes and an original missing from the cache.
  - `add` with an identifier or `--as` value containing a path separator or `..` is rejected.
  - Any project command run outside a project fails naming `infradb init`.
- **Verification:** Command tests pass using connector cassettes and real DVC.

### U10. Restore and sharing

- **Goal:** Rebuild a project's database from its pointer files on any machine, and share originals through a DVC remote.
- **Requirements:** R14, R21
- **Dependencies:** U9
- **Files:** `src/infradb/restore.py`, `src/infradb/cli.py`, `tests/test_restore.py`
- **Approach:** `restore` configures the shared cache if the clone lacks it, then follows KTD15. A fresh download repeats the method and format recorded in the pointer file. When the pointer's tool version differs from the installed one, `restore` prints a warning. `remote set <url-or-path>` writes the DVC remote to the project's committed config, and refuses a URL that embeds a username, password or token, naming DVC's git-ignored local config for remote credentials. `push` uploads the originals of the current pointer files, skipping any whose recorded access classification is not open unless `--include-restricted` is given, and lists what it skipped. When a restore cannot find a restricted original and the analyst's key cannot download it, the failure says the dataset needs the analyst's own access.
- **Test scenarios:**
  - A clone on a machine whose cache holds every pinned version restores with no network request. Covers F3.
  - A clone with an empty cache and a remote holding the versions restores from the remote. Covers AE12.
  - A clone with an empty cache, no remote and a portal still serving identical bytes restores and leaves the pointer file unchanged. Covers AE7.
  - With one version unavailable everywhere and the portal serving different data, restore fails naming that dataset, builds nothing and leaves an existing database untouched. Covers AE3.
  - With two versions unavailable, both are named in one failure.
  - Checking out an earlier commit and restoring yields that commit's versions.
  - A plain `push` uploads the open original and skips the `Shared` one, naming it. With `--include-restricted` both are uploaded. Covers AE13.
  - A restore missing a `Shared` original, with a key that lacks access, fails naming the dataset and the access it needs. Covers AE13.
  - `push` with no remote configured fails naming `remote set`.
  - `remote set` with a URL containing a password is refused and nothing is written.
- **Verification:** Restore tests pass with a local directory as the DVC remote.

### U11. First-release coverage, defaults and documentation

- **Goal:** The four companies are covered with default sets, and a new user can follow the README from clone to query.
- **Requirements:** R15, R16, R17
- **Dependencies:** U4, U10
- **Files:** `src/infradb/portals.yaml`, `src/infradb/defaults.yaml`, `README.md`, `.github/workflows/release.yml`, `tests/test_defaults.py`, `tests/test_end_to_end.py`
- **Approach:** Select each company's defaults from the live catalogue by the rule in KTD12 and list them in `defaults.yaml`. Anglian Water's are the company boundary, sewerage catchment and storm overflow datasets. `add --defaults <company>` adds each one and reports per-dataset outcomes without stopping at the first failure. Add `.github/workflows/release.yml` for KTD17, using PyPI trusted publishing behind a GitHub environment that requires the owner's approval. No release is tagged or published as part of this work without the owner saying so. The README covers installation, obtaining and storing keys, running project commands with `uv run`, the commands, how pins and commits relate, attaching the project database read-only from an analyst's own database, sharing through a remote and who may read it, and adding a company through configuration.
- **Test scenarios:**
  - Every identifier in `defaults.yaml` exists in the recorded catalogue for its portal.
  - No Cadent default is a per-local-authority dataset.
  - `add --defaults` with one failing dataset adds the rest and exits non-zero naming the failure.
  - An offline end-to-end test runs `init`, `catalogue refresh`, `add`, a join query, `refresh` and `restore` in a clone, using cassettes.
  - A `live`-marked test adds one small open dataset from each of the four companies.
- **Verification:** The end-to-end test passes offline, and the README steps work from a fresh clone.

---

## Verification Contract

| Gate | Command | Applies to |
|---|---|---|
| Locked install | `uv sync --locked` | Every unit |
| Lint | `uv run ruff check` and `uv run ruff format --check` | Every unit |
| Types | `uv run pyrefly check` | Every unit |
| Offline tests | `uv run pytest` | Every unit |
| Live portal tests | `uv run pytest -m live` | U3, U4, U11, run by hand before the pull request |
| Keyed checks | Listed below, run once the repository owner has added keys | U3, U6, U9 |

Keyed checks, which need real portal keys:

- A key sent in the `Authorization` header downloads a UKPN dataset that returns an empty file without one.
- A `Shared` Cadent dataset loads with a key that has access.
- The Cadent national pipe dataset, about 2.3 million records, downloads completely and passes the row-count check.

The first check is a gate on U3 and must pass. A failure of either of the other two is fixed before release or recorded in the README as a known limit.

---

## Definition of Done

- Every unit's test scenarios exist as tests and pass under `uv run pytest`.
- Lint, format and type gates pass in CI on the branch.
- AE1 to AE13 are each covered by a named test.
- The live portal tests have passed once against all four companies.
- The keyed checks have been run. The first has passed, and each of the other two has passed or is recorded in the README.
- The README takes a new user from a fresh clone to a query across two companies' tables.
- The Stream byte-stability result is recorded in the README.
- The release workflow exists and has not published anything without the owner's confirmation.
- No code from abandoned approaches, unused modules or debugging output remains in the diff.
