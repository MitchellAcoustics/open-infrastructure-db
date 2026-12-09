# infradb

`infradb` finds, downloads and versions open data published by UK infrastructure companies,
and builds the datasets you choose into one DuckDB database per project.

It covers four companies in this release:

| Company | Sector | Portal name | Portal |
|---|---|---|---|
| UK Power Networks | electricity | `ukpn` | ukpowernetworks.opendatasoft.com |
| SP Energy Networks | electricity | `spen` | spenergynetworks.opendatasoft.com |
| Cadent | gas | `cadent` | cadentgas.opendatasoft.com |
| Anglian Water | water | `stream` | streamwaterdata.co.uk (the Stream hub, shared by the water companies) |

What it does:

- **Catalogue.** Lists every dataset on those portals so you can search them offline.
- **Download and pin.** Downloads a dataset, checks that every record arrived, and pins the
  exact version in a small pointer file that you commit to git.
- **Tidy.** Renames columns to snake case, stores geometry in British National Grid
  (EPSG:27700) and adds four columns saying where each row came from. It never changes a
  value, and it records every renamed column.
- **Build.** Loads the tidied tables into `infrastructure.duckdb`.
- **Restore.** Rebuilds the same database, byte for byte from the same originals, on another
  machine or from an older commit.

It does not merge datasets from different companies into a common schema. Each dataset
becomes its own table.

## Requirements

- [uv](https://docs.astral.sh/uv/) and git.
- Python 3.13 or later (uv installs it for you).
- Network access on first use: DuckDB downloads its spatial extension once.

## Quick start

```console
$ uvx infradb catalogue refresh                 # list what the portals publish (about 30 s)
$ uvx infradb search overhead lines --company "UK Power Networks"
$ uvx infradb init my-analysis                  # create a project
$ cd my-analysis
$ uv run infradb keys set ukpn                  # once per machine, see "Keys" below
$ uv run infradb add ukpn/ukpn-33kv-overhead-lines
$ uv run infradb add --defaults "Anglian Water"
$ git add -A && git commit -m "Pin first datasets"
```

Until `infradb` is published on PyPI, install it from this repository instead:

```console
$ REPO=https://github.com/mitchellacoustics/open-infrastructure-db
$ uvx --from git+$REPO infradb init my-analysis --tool-source $REPO
```

To try it from a local clone of this repository, create the project beside the clone. The
project then runs your checkout as it is, including edits you make to it:

```console
$ uv run infradb init ../my-analysis --tool-source .
```

Then query the database with any DuckDB client:

```sql
INSTALL spatial; LOAD spatial;
ATTACH 'my-analysis/infrastructure.duckdb' AS infra (READ_ONLY);

-- Which storm overflows lie within 100 m of a 33 kV overhead line?
SELECT o.id, l._company
FROM infra.stream__anglian_water_storm_overflow_activity o
JOIN infra.ukpn__33kv_overhead_lines l ON ST_DWithin(o.geom, l.geo_shape, 100);
```

Attach it read-only from your own analysis database, as above. `infradb build` replaces the
file, so keep your own tables elsewhere.

### Browsing the catalogue

The catalogue has a `datasets` view with every dataset the covered portals publish, added or
not, one row each. It holds the title, description, company, sector, licence, access, formats,
field names, keywords, record count and last update on the portal, plus whether the dataset is
archived on this machine and whether its portal still lists it. Print the statement that opens
it:

```console
$ infradb catalogue attach
Catalogue: /home/you/.local/share/infradb/catalogue.duckdb
Run this in DuckDB, DBeaver or any other DuckDB client:
ATTACH '/home/you/.local/share/infradb/catalogue.duckdb' AS catalogue (READ_ONLY);
SELECT * FROM catalogue.datasets;
...
```

With the project database attached as `infra`, as above, one query can use both:

```sql
-- Every gas dataset with geometry, and whether this project already has it
SELECT d.ref, d.title, d.records_count, t.table_name IS NOT NULL AS in_project
FROM catalogue.datasets d
LEFT JOIN infra._infradb_tables t ON t.portal = d.portal AND t.dataset = d.dataset_id
WHERE d.sector = 'gas' AND d.has_geometry AND NOT d.removed;
```

From Python, `infradb.connect()` opens the project you are in, read-only, with the catalogue
already attached, so project tables keep their own names:

```python
import infradb

con = infradb.connect()  # or infradb.connect("path/to/my-analysis")
con.sql("SELECT ref, title FROM catalogue.datasets WHERE list_contains(keywords, 'grid')").show()
con.close()
```

While any client holds the catalogue open, every `infradb` command that uses it fails,
including `search` and `show`, until that client runs `DETACH catalogue;` or closes its
connection. Close the `infradb.connect()` connection before running `infradb` commands.

## Keys

The Opendatasoft portals (`ukpn`, `spen`, `cadent`) return an empty file to anyone without an
API key. Register on the portal, create a key under your account's API keys page, then store
it once per machine:

```console
$ uv run infradb keys set ukpn
API key for ukpn (ukpowernetworks.opendatasoft.com): ········
```

The key is saved in DVC's user-level config file, readable only by you, and is sent in the
`Authorization` header. It is never written into a project, a URL or a log. The Stream hub
needs no key.

Some datasets are published under a sharing agreement rather than an open licence. The
catalogue shows these with access `Shared`, and `infradb show` says whether your key can
read them. Request access on the portal first.

## Projects

`infradb init <dir>` creates a git repository holding:

| File | Purpose | Commit it? |
|---|---|---|
| `infradb.yaml` | Which dataset each table is built from | yes |
| `data/raw/<portal>/<dataset>.<ext>.dvc` | Pointer file: checksum and provenance of one original | yes |
| `data/raw/<portal>/<dataset>.metadata.json` | What the portal says about the dataset and its columns, as published | yes |
| `data/tidy/<table>.schema.json` | Published and stored name and type of every column | yes |
| `dvc.yaml`, `dvc.lock` | The tidy and build pipeline, and what it last produced | yes |
| `pyproject.toml`, `uv.lock` | The exact `infradb` release the project uses | yes |
| `data/raw/...`, `data/tidy/*.parquet` | The data itself | no (git-ignored) |
| `infrastructure.duckdb` | The database | no (git-ignored) |

Run project commands with `uv run infradb ...` from inside the project. That runs the
`infradb` release locked in the project's `uv.lock`, so everyone on the project tidies data
the same way. A command refuses to run if a different version is used.

No command commits for you. Each one ends by listing the files to commit. **A commit is a
version of your whole dataset collection:** check out any commit, run
`uv run infradb restore`, and you have the database as it was then.

### Commands

<!-- commands:begin (generated by scripts/command_docs.py; do not edit) -->
| Command | What it does |
|---|---|
| `infradb search` | Search the catalogue by title, description, keywords and field names. |
| `infradb show` | Show everything the catalogue holds about one dataset. |
| `infradb init` | Create a project: a git repository that pins datasets and builds one database. |
| `infradb build` | Rebuild the project database from the pinned originals. |
| `infradb tidy` | Tidy one dataset's original into its Parquet file. Run by the pipeline. |
| `infradb add` | Download a dataset, pin its version and build it into the project database. |
| `infradb refresh` | Take newer data from the portals, when there is any and it validates. |
| `infradb remove` | Remove a dataset from the project and rebuild the database without it. |
| `infradb status` | Show each table's pinned version, and whether it is committed and archived here. |
| `infradb restore` | Fetch the exact pinned version of every dataset and rebuild the database. |
| `infradb push` | Upload the pinned originals to the team's shared location. |
| `infradb catalogue refresh` | List every dataset on the covered portals into this machine's catalogue. |
| `infradb catalogue attach` | Print the SQL that opens the catalogue, and its datasets view, in any DuckDB client. |
| `infradb keys set` | Store an API key for a portal in DVC's user-level config on this machine. |
| `infradb remote set` | Set where this project's originals are shared, in the committed DVC config. |
<!-- commands:end -->

Every argument and option is listed in the
[command reference](https://github.com/mitchellacoustics/open-infrastructure-db/blob/main/docs/commands.md),
and by `infradb <command> --help`.

Commands that take a while (`catalogue refresh`, `add`, `refresh`, `build`, `restore`,
`push`) show what they are doing: in a terminal, one line that updates in place with the
time elapsed; in a log or pipe, one line per step on stderr. With several datasets each
result is printed as soon as it is known.

### What a download guarantees

- The row count of the downloaded file equals the count the portal reported just before the
  download. A mismatch is retried once, then fails.
- A failed download or a failed check leaves the project exactly as it was: the earlier
  pointer file, original and table stay in place.
- `refresh` asks the portal whether the dataset changed before downloading. If the portal
  re-published identical data, the pointer file is left untouched.
- The portal's description of the dataset is saved with every download. If it cannot be
  read, the `add` or `refresh` fails and nothing is changed.

### What the database says about the data

Each `add` and `refresh` saves the portal's own record of the dataset (its title,
description, keywords and what it says about each column) in
`data/raw/<portal>/<dataset>.metadata.json`. The build puts it in the database in three
places:

- **Comments.** Each table's comment is its dataset title. Each column's comment is the
  portal's description of it, or its label when the portal gives no description and the
  label differs from the published name. `DESCRIBE` and most database clients show them.
- **`_infradb_columns`** has one row per column of every table: `table_name`,
  `column_name`, `position`, `published_name`, `label`, `description`, `portal_type` and
  `stored_type`.
- **`_infradb_tables`** has one row per table. Beside the checksum and row count it holds
  `title`, `description`, `publisher`, `licence`, `access`, `subject` (a list),
  `coverage`, `update_frequency`, `issued` and `source_url`.

To find every column about voltage, in any table:

```sql
SELECT t.title, c.table_name, c.column_name, c.description
FROM _infradb_columns c JOIN _infradb_tables t USING (table_name)
WHERE c.description ILIKE '%voltage%' OR c.label ILIKE '%voltage%';
```

- Text is kept as the portal published it, including any HTML markup. A value the portal
  does not publish is null. Fields that only one portal has are not in the tables; read
  them from the saved file.
- When `refresh` finds the data unchanged but its description edited, it saves the new
  description, rebuilds and reports `metadata updated`. `licence` and `access` do not
  change: they stay as they were when the pinned data was retrieved.
- Stream publishes no column descriptions, so Stream tables have a title, description and
  tags, and column labels where they differ from the names.
- A dataset added with an earlier release has no saved description until its next
  `refresh`. Until then its table has comments on the four added columns only.

### What tidying changes

- Column names become lower-case ASCII snake case. Two names that collide get `_2`, `_3`.
- Geometry is stored as `GEOMETRY('EPSG:27700')`. Opendatasoft data arrives in longitude and
  latitude and is transformed. Stream data is requested in EPSG:27700.
- `_company`, `_portal`, `_dataset` and `_retrieved` are added to every row.
- Types are kept as published. A CSV column becomes a number or date only if every value
  converts and reads back identically, so `007` stays text. The schema file says why a
  column stayed text.

Formats are tried in the order Parquet, shapefile, GeoJSON, CSV, and the first one the
dataset offers is used.

## Restoring and sharing

Originals are kept once per machine in a shared archive, so two projects that pin the same
version store it once. `infradb restore` looks for each pinned version, by checksum, in:

1. this machine's archive,
2. the team's shared location, if one is set,
3. the portal, accepting the download only if its checksum equals the pin.

If any version cannot be found, restore names every missing dataset, builds nothing and
leaves an existing database untouched. Portals overwrite their data when it changes, so
step 3 only works until the publisher's next update. Set a shared location to be safe:

```console
$ uv run infradb remote set s3://our-bucket/infradb     # or a path on a shared drive
$ uv run infradb push
```

The shared location is a [DVC remote](https://dvc.org/doc/user-guide/data-management/remote-storage)
and is written to the project's committed `.dvc/config`. Do not put credentials in it:
`remote set` refuses a location that contains any. Store them in DVC's git-ignored local
config, for example `dvc remote modify --local shared password <password>`.

`push` uploads openly published originals only. Datasets with access `Shared`, and data
that only an API key can read (recorded as `key required`), are skipped and named, because
not everyone who can read the shared location may be entitled to them. A version keeps the
terms it was retrieved under: if a portal later restricts or opens a dataset, the version
already pinned keeps its label and only versions fetched from then on take the new one. Use
`--include-restricted` only when everyone with read access to that location is covered by
the sharing agreement. A colleague restoring without the restricted originals is told which
datasets need their own key.

The data of a restricted dataset is never committed, but its description is: the
`.metadata.json` file of every dataset, restricted ones included, is in git, with the
dataset's title, description and column names and descriptions. Share the repository
itself only with people entitled to see that those datasets exist and what they contain.

## Default datasets

`infradb add --defaults "<company>"` adds that company's openly licensed asset and network
geography, listed in [`src/infradb/defaults.yaml`](src/infradb/defaults.yaml):

- **UK Power Networks:** licence boundaries, grid, primary and secondary sites, overhead
  lines at every voltage, poles and towers.
- **SP Energy Networks:** licence boundaries, primary substation areas, transmission
  substations and circuits. Its line and point asset datasets are published under a
  shared-data licence, so they are not defaults.
- **Cadent:** the national gas pipe dataset (about 2.3 million pipes) and above-ground
  assets. The per-local-authority copies of the pipe data are never defaults.
- **Anglian Water:** supply and wastewater boundaries, sewerage catchments and storm
  overflows.

## Adding a company or portal

Portals are configuration. To add an Opendatasoft portal, or to name another water company
on the Stream hub, create `portals.yaml` in the `infradb` config directory
(`~/.config/infradb/` on Linux) with the same shape as
[`src/infradb/portals.yaml`](src/infradb/portals.yaml):

```yaml
portals:
  nged:
    type: opendatasoft
    url: https://connecteddata.nationalgrid.co.uk
    company: National Grid Electricity Distribution
    sector: electricity
    formats: [parquet, shp, geojson, csv]
```

A `defaults.yaml` beside it adds default sets in the same way. A portal that is neither
Opendatasoft nor an ArcGIS Hub needs a new connector in `src/infradb/connectors/`.

The catalogue and archive live in the user data directory (`~/.local/share/infradb/` on
Linux). Set `INFRADB_HOME` to put them elsewhere, for example on a larger disk.

## Known limits

- **Stream downloads are assembled by the tool.** A Stream layer is fetched page by page
  and written as one newline-delimited GeoJSON file. Two downloads of the same unchanged
  layer were byte-identical when tested on 2026-12-03 (Anglian Water storm overflows, 1,439
  features, and sewerage catchments, 1,142 features), so restore-from-portal works for
  Stream while the layer is unchanged. Esri does not promise this.
- **Stream record counts** are not in the catalogue listing. They are read when a dataset
  is added.
- **Shared datasets** were tested with one Cadent dataset the test key could read
  (`cadent-timeline`). Cadent's shared pipe datasets need access that key did not have.
- **Large datasets are slow to download.** Cadent's national pipe dataset (2,288,308 records,
  a 314 MB Parquet file) took about 16 minutes to export and download when tested, and passed
  the row-count check.
- **File Geodatabase items** on the Stream hub are catalogued but cannot be added.
- Opendatasoft exports always arrive in longitude and latitude, because the download tool
  (DVC) drops the query string that would ask for another reference system. The transform
  to EPSG:27700 is done by DuckDB and matched the portal's own EPSG:27700 export to the
  millimetre when tested.

- **The database and the catalogue need DuckDB 1.5 or later to open.** Both are written in
  the DuckDB 1.5 file format, so tools that embed DuckDB 1.5 can read them as well as DuckDB 2.
  A tool that embeds an older DuckDB reports that the file was "created with a newer version"
  and cannot open it. A catalogue written by an earlier version of infradb, in the DuckDB 2
  format, is converted the first time a command opens it.

## Development

```console
$ uv sync --locked
$ uv run prek install        # once per clone: run the checks before every commit
$ uv run prek run --all-files
$ uv run pytest              # offline, against local fake portals
$ uv run pytest -m live      # against the real portals; needs keys stored on this machine
```

The checks are set in `prek.toml`: whitespace and file-format checks, `ruff check --fix`,
`ruff format` and `pyrefly check`. A check that fixes a file stops the commit; stage the fix
and commit again.

The commands table above and `docs/commands.md` are generated from the help text in
`src/infradb/cli.py`. After changing a command or its help, run
`uv run python scripts/command_docs.py` and commit the result. The test suite fails if they
are out of date.

Releases are published to PyPI by `.github/workflows/release.yml` when a `v*` tag is
pushed, after the repository owner approves the run in the `pypi` environment.

## Licence

See [LICENSE](LICENSE). Each dataset keeps its publisher's licence, which `infradb show`
reports.
