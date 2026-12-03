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
It keeps a searchable catalogue of everything the covered portals publish, and adds chosen datasets to one local database after downloading, archiving and mechanically tidying them.
Each analysis project carries a lock file recording which datasets and retrieval dates it uses.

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

<!-- ce-section: work-relationships -->
### How This Work Fits Together

This plan covers the raw working base: catalogue, local database and version pinning.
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
- A3. Company open data portal: the external source of catalogue entries and data.

### Requirements

**Catalogue and discovery**

- R1. The catalogue lists every dataset published on each covered portal, whether or not its data has been added.
- R2. An analyst can search the catalogue by keyword and filter it by company and sector.
- R3. Each catalogue entry shows the dataset's title, description, published field names, licence, format, last-updated date on the portal, and whether it is in the local database.

**Adding and refreshing data**

- R4. An analyst adds a dataset to the local database with one command naming the catalogue entry.
- R5. Adding a dataset on a supported portal type requires no new code.
- R6. Every download is archived unmodified under its retrieval date, and a refresh never deletes earlier downloads.
- R7. Refreshing happens only when an analyst asks for it, for one dataset or for all added datasets.

**Consistency of loaded data**

- R8. Each dataset is loaded as its own table and keeps all of its published fields.
- R9. Column names follow one naming style across all tables, and the catalogue records the published name for each renamed column.
- R10. Every row carries the same provenance fields: company, portal, dataset and retrieval date.
- R11. Dates, numbers and geometry are stored as proper types, with all geometry in one coordinate reference system.
- R12. All added datasets are queryable together in one database, including joins across companies and sectors.

**Version pinning**

- R13. An analysis project has a lock file recording each dataset it uses and the retrieval date of that dataset.
- R14. Given a lock file, the tool rebuilds the database to those exact versions when the dated originals are available, and otherwise fails naming the datasets it could not restore.

**Operation and coverage**

- R15. A new user gets a working database from a fresh clone on their own machine, with no hosted service.
- R16. The first release covers UK Power Networks, SP Energy Networks, Cadent and Anglian Water, with their asset and network datasets added by default.
- R17. Covering another company whose portal type is already supported requires configuration only.

### Key Flows

```mermaid
flowchart TB
  P[Company portals] --> C[Catalogue of all datasets]
  C -->|analyst adds a dataset| O[Dated original archived]
  O --> T[Mechanical tidy-up]
  T --> D[One local database]
  D --> L[Project lock file records dataset and retrieval date]
  L -->|colleague restores| O
```

- F1. Discover and add a dataset
  - **Trigger:** An analyst needs data they do not yet have.
  - **Actors:** A1, A3
  - **Steps:** The analyst searches the catalogue, reads the entry, and adds the dataset. The tool downloads it, archives the original, tidies it and loads it.
  - **Outcome:** The dataset is a table in the local database beside everything already added.
  - **Covered by:** R1, R2, R3, R4, R6, R8, R9, R10, R11, R12
- F2. Refresh
  - **Trigger:** An analyst wants the latest published version.
  - **Actors:** A1, A3
  - **Steps:** The analyst refreshes one dataset or all. New originals are archived beside the old ones, and the database shows the new version.
  - **Outcome:** The database is current and earlier versions remain restorable.
  - **Covered by:** R6, R7
- F3. Pin and restore project inputs
  - **Trigger:** An analyst starts or resumes a project, or a colleague picks it up.
  - **Actors:** A1, A2
  - **Steps:** The analyst pins the project's datasets into a lock file. Later, the analyst or a colleague restores from it.
  - **Outcome:** The database holds the pinned versions, or the tool reports which ones are unavailable.
  - **Covered by:** R13, R14

### Acceptance Examples

- AE1. **Covers R1, R3.** Given a covered portal publishes a half-hourly power flow dataset that nobody has added, when an analyst searches for it, then the entry appears with its fields and licence and is marked as not in the local database.
- AE2. **Covers R6, R14.** Given a dataset was added in October and refreshed in December, when a project whose lock file pins the October retrieval is restored on the same machine, then the table holds the October data and the December original is still archived.
- AE3. **Covers R14.** Given a colleague's machine has no October original and the portal now serves only the December version, when they restore that lock file, then the restore fails and names the dataset, and no table is silently replaced with the December data.
- AE4. **Covers R9.** Given a published column named `Primary Substation Name`, when the dataset is added, then the table has a column in the common naming style and the catalogue shows the published name it came from.
- AE5. **Covers R8, R12.** Given UK Power Networks and SP Energy Networks substation datasets are both added, when an analyst queries the database, then they are two separate tables with their own fields, and a single query can join either to a Cadent table by location.
- AE6. **Covers R5, R17.** Given a company not in the first release publishes on a portal type already supported, when it is added through configuration, then its datasets appear in the catalogue and can be added without new code.

### Success Criteria

- Starting a new analysis, an analyst goes from "which data do I need" to querying it in the database within minutes, without writing dataset-specific loading code.
- For any table in the database, an analyst can say which company published it, when it was retrieved and which published dataset it came from.
- The asset network analysis can start from this database without first reshaping files.

### Scope Boundaries

**Deferred for later**

- Sharing dated originals between colleagues, so a lock file restores on any machine.
- Scheduled refreshes, and alerts when a company changes a dataset.
- A shared team copy or a public release of the database.
- Querying past versions of a dataset inside the database.
- Companies beyond the four in R16.

**Outside this work**

- Deciding that fields or records from different companies mean the same thing, merging companies' datasets into common tables, or attaching derived reference keys such as licence area.
- The asset network analysis and any other analysis built on the database.
- Data that needs an approved account, a paid licence or a non-disclosure agreement.
- Reports, PDFs and spreadsheets published outside the open data portals.

### Dependencies / Assumptions

- The tooling follows modern Python data engineering practice. No other technology constraint was set.
- Data in scope is openly licensed and reachable with at most a free API key, which each analyst supplies.
- Assumption, unverified: most portals serve only the latest version of a dataset, so past versions exist only as archived originals.
- Assumption, unverified: the four first-release companies publish through a small number of shared portal technologies, which is what makes R5 and R17 achievable.
- Portal interfaces and dataset identifiers change without notice. Breakage on the portal side is expected and must be visible to the analyst when a refresh fails.

### Outstanding Questions

**Deferred to Planning**

- Which portal technologies do the four first-release companies use, and how many distinct connectors does that imply?
- Which database engine and file formats suit local, spatial, multi-table querying?
- Where on a machine do the archive and database live, so that several projects share one store?
- How often is the catalogue itself refreshed, and is that part of R7's refresh or a separate action?
- Which datasets count as "asset and network datasets" for the default set in R16?
- How are per-dataset licence and attribution terms recorded so a later public release stays possible?
