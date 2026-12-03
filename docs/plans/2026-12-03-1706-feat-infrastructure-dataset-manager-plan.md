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
- **Open blockers:** None.

---

## Product Contract

### Summary

A dataset manager for open data published by UK infrastructure companies.
It keeps a searchable catalogue of everything the covered portals publish, and downloads, archives and mechanically tidies the datasets an analyst chooses.
Each analysis project has its own database built from one shared archive on the machine, and a lock file recording exactly which dataset versions it uses.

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

<!-- ce-section: work-relationships -->
### How This Work Fits Together

This plan covers the raw working base: catalogue, archive, per-project databases and version pinning.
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
- A2. Colleague: recreates another analyst's project inputs from its lock file.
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

- R13. An analysis project has a lock file recording each dataset it uses, with the retrieval date and content checksum of the version used.
- R14. Given a lock file, the tool rebuilds the project's database to those exact versions, matching on checksum from the archive or a fresh download, and otherwise fails naming the datasets it could not restore.
- R19. Each project has its own database, so adding, refreshing or restoring in one project never changes another project's tables.
- R20. All projects on a machine draw from one shared archive, so a version is downloaded and stored once.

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
  D --> L[Project lock file: dataset, date, checksum]
  L -->|restore by checksum| O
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
  - **Steps:** The analyst refreshes one dataset or all of a project's datasets. A changed version is archived beside the old ones, and the project's database and lock file move to it.
  - **Outcome:** The project is current, earlier versions remain restorable, and other projects are untouched.
  - **Covered by:** R6, R7, R18, R19
- F3. Pin and restore project inputs
  - **Trigger:** An analyst resumes a project, or a colleague picks it up.
  - **Actors:** A1, A2
  - **Steps:** The analyst or colleague restores from the lock file. The tool takes each version from the archive, or downloads it and checks the checksum.
  - **Outcome:** The project's database holds the pinned versions, or the tool reports which ones are unavailable.
  - **Covered by:** R13, R14, R20

### Acceptance Examples

- AE1. **Covers R1, R3.** Given a covered portal publishes a half-hourly power flow dataset that nobody has added, when an analyst searches for it, then the entry appears with its fields, licence and access classification and is marked as not in the local archive.
- AE2. **Covers R6, R14, R19.** Given a dataset was added in October and a changed version was fetched in December for another project, when the project whose lock file pins the October version is restored on the same machine, then its table holds the October data and the other project still holds the December data.
- AE3. **Covers R14.** Given a colleague's machine has no archived copy of the pinned version and the portal now serves different data, when they restore that lock file, then the restore fails and names the dataset, and no table is silently built from the newer data.
- AE4. **Covers R9.** Given a published column named `Primary Substation Name`, when the dataset is added, then the table has a column in the common naming style and the catalogue shows the published name it came from.
- AE5. **Covers R8, R12.** Given UK Power Networks and SP Energy Networks substation datasets are both added to a project, when an analyst queries its database, then they are two separate tables with their own fields, and a single query can join either to a Cadent table by location.
- AE6. **Covers R5, R17.** Given a company not in the first release publishes on a portal type already supported, when it is added through configuration, then its datasets appear in the catalogue and can be added without new code.
- AE7. **Covers R13, R14.** Given a colleague has no archived copy but the portal still serves data with the pinned checksum, when they restore the lock file, then the restore succeeds even though their retrieval date differs.
- AE8. **Covers R6.** Given a dataset has not changed on the portal, when an analyst refreshes it, then no new version is archived and the lock file is unchanged.
- AE9. **Covers R18.** Given a dataset whose catalogue entry reports 72,750 records and an analyst whose key is missing, when the portal returns a successful but empty file, then the add fails naming the dataset and the missing key, and nothing is archived.
- AE10. **Covers R3, R4.** Given a Cadent dataset classified as Shared, when an analyst whose key has been granted access adds it, then it loads like any other dataset; when an analyst without access tries, the add fails naming the dataset.
- AE11. **Covers R11.** Given an asset identifier column whose values have leading zeros, when the dataset is added, then the column stays as text and the values are unchanged.

### Success Criteria

- Starting a new analysis, an analyst goes from "which data do I need" to querying it in the database within minutes, without writing dataset-specific loading code.
- For any table in a project's database, an analyst can say which company published it, when it was retrieved and which published dataset it came from.
- The asset network analysis can start from this database without first reshaping files.

### Scope Boundaries

**Deferred for later**

- Sharing archived originals between colleagues, for versions a portal no longer serves.
- Scheduled refreshes, and alerts when a company changes a dataset.
- A shared team copy or a public release of the database.
- Querying past versions of a dataset inside the database.
- Default datasets for companies beyond the four in R16.

**Outside this work**

- Deciding that fields or records from different companies mean the same thing, merging companies' datasets into common tables, or attaching derived reference keys such as licence area.
- The asset network analysis and any other analysis built on the database.
- Data that needs a paid licence, and obtaining access agreements on an analyst's behalf.
- Reports, PDFs and spreadsheets published outside the open data portals.

### Dependencies / Assumptions

- The tooling follows modern Python data engineering practice. No other technology constraint was set.
- Data in scope is whatever the analyst's own key can reach on a covered portal. Each analyst supplies their keys.
- Checked on 2026-12-03: UK Power Networks, SP Energy Networks and Cadent all publish through Opendatasoft, and Anglian Water publishes through the Stream water-sector hub on ArcGIS Hub. Each catalogue can be listed without a key.
- Checked on 2026-12-03: most datasets on the three Opendatasoft portals return a successful but empty response without a key, so a key per portal is needed in practice.
- Checked on 2026-12-03: Anglian Water publishes no pipe, main, pumping station or treatment works inventory. Its default set in R16 is company boundaries, sewerage catchments and storm overflow locations.
- The Stream hub holds about 300 datasets from about 20 water companies, identified by publishing account and title and not by a company field.
- Assumption, unverified: portals serve only the latest version of a dataset, so a past version is restorable only from an archive.
- Assumption, unverified: registering on each portal issues a key without manual approval. If not, the first run for a new user takes longer than minutes.
- Portal interfaces and dataset identifiers change without notice. Breakage on the portal side is expected and is reported under R18.

### Outstanding Questions

**Deferred to Planning**

- Which database engine and file formats suit local, spatial, multi-table querying, with one database per project?
- Where on a machine does the shared archive live?
- How often is the catalogue itself refreshed, and is that part of R7's refresh or a separate action?
- Which datasets form the default set for each electricity and gas company in R16? Cadent publishes the same pipe data as one national dataset of about 2.3 million records and as several hundred per-local-authority datasets, so the default should avoid loading duplicates.
- How is a company attributed to each dataset on the Stream hub, and how many end up unknown?
- On the Stream hub, new periods are published as new datasets and not as updates. How does an analyst find the newer period of a dataset they have added?
- When coordinates are published as plain columns and not as geometry, does the tool create geometry, and by what rule that stays mechanical?
- Should the lock file also record the tool version, so a restore can warn when the tidy-up rules have changed since the project was pinned?
- After a restore where only some versions are available, is the project's database left unchanged or partly rebuilt?
- What export limits apply to an authenticated key on very large datasets, such as a 41.9 million row power flow dataset?
- How are per-dataset licence and attribution terms recorded so a later public release stays possible?
