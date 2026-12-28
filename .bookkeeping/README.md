# .bookkeeping: the data-system record

> **Historical since 15 Nov 2026.** `archived/data_flow.md`, `archived/data_flow.svg` and `archived/tools/` describe the old store
> (`raw.duckdb`, `edgar.duckdb`, `history.duckdb`, `.store/prices.duckdb`), which #860 removed. They are not kept
> current; the layout today is [docs/data_architecture.md](../docs/data_architecture.md). Nothing
> here is regenerated any more, and the archived generator no longer matches the archived page.

This folder is the plain record of how RevenueChaser's data works: where each dataset comes from, which code
writes it, where it is stored, how it is stored and how long it stays. It also tracks the data study (phases 1-4)
as its decisions land. The code is the source of truth; every value here cites a `path:line` at the commit named
in `archived/tools/flow_data.py` (`AS_OF`).

| File | What it is |
|---|---|
| [archived/data_system.md](archived/data_system.md) | How the data system works, in prose: layers, store files, jobs, write rules, retention, backups, source links. |
| [archived/data_flow.md](archived/data_flow.md) | One row per dataset: source, writer function, file, table, key, write rule, how long it stays, and the planned target. Generated. |
| [archived/data_flow.svg](archived/data_flow.svg) | The overview chart: sources, then the jobs that write, then where it is stored. Generated. |
| [archived/tools/](archived/tools/) | The generator of both files and its data, kept as they were. |

Related docs that stay authoritative for their own subject: [docs/data_architecture.md](../docs/data_architecture.md)
(storage layout, stages, schema evolution, backups) and [docs/data_retrieval.md](../docs/data_retrieval.md) (Fetch vs
Refresh).
