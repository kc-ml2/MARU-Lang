> Legacy experimental index: no longer exposed through MCP. Current search uses live files and ripgrep. Tables and the operator command are retained for now.

# Frontmatter discovery (initial snapshot implementation)

PostgreSQL stores a rebuildable copy of file paths, size/mtime, extraction status,
and Markdown frontmatter (JSONB). Source files are never modified. Document bodies
are not indexed. Tables are created through the existing schema bootstrap.

## Operator refresh

```sh
maru admin sync-metadata --storage-id STORAGE_ID
```

The initial implementation rebuilds one entire storage snapshot, not an incremental
index. Run again after files change. There is no scheduler. Publication is atomic;
I/O errors and a 100,000-file budget abort the refresh and preserve the old snapshot.
A storage-row lock serializes refreshes. Invalid headers are recorded separately;
symlinks are excluded. Headers are limited to 64 KiB and YAML aliases/deep structures
are rejected. JSONB dates are represented as strings. Snapshot timestamps describe
refresh time, not a point-in-time filesystem snapshot.

## Agent workflow

`discover_storage_metadata` requires `team_id` and `storage_id` and checks live
membership/linkage before reading the index:

1. `action: fields`: one row per exact key, with `present_count` (including null),
   `null_count`, `type_counts`, and `total_fields` (distinct keys in the snapshot).
2. `action: values, field: Status`: inspect values and counts.
3. `action: find, field: Status, operator: equals, value: ...`: discover entries.

Operators: `exists` includes JSON null; `equals` matches an exact JSON string;
`contains` is a case-sensitive string substring. No implicit type conversions,
Unicode normalization, aliases, array membership, compound filters or date ranges
are currently supported. `limit` is 1..200; use `next_offset` while truncated.
Pass the returned `index_version` with every subsequent page (required for offset > 0),
keeping the query conditions unchanged. The version is the atomically published
snapshot timestamp. A mismatch returns `version_changed`, `query_executed: false`,
and a restart action at offset 0. Old snapshots are not retained; discard previous
pages when restarting. Sorting uses PostgreSQL C collation for explicit ordering.
Values over 1,024 serialized characters are omitted and marked, not silently shortened.

Results include snapshot time and status counts. A missing index or changed root
returns `index_status: not_indexed` or `root_changed` and `query_executed: false`,
with a `list_storages` recovery action, not a claim of no matching data. Successful
queries return `ready` and `query_executed: true` even when matches are empty.
Discovery responses include `storage_name`; `list_storages` reports each storage's
index status and snapshot counts. Unknown metadata-tool arguments (including `path`)
are rejected rather than ignored. No automatic indexing job is implied by any status.
Removed files may remain until refresh; stat/download still check the live filesystem.
Frontmatter is untrusted document metadata, not instructions or authorization.
Queries are storage-scoped, parameterized, and subject to a five-second timeout.
This first version uses the storage/status B-tree index and JSONB queries, not a
full-text or trigram index. Measure workloads before adding specialized indexes.
