# MCP audit events

Apply `migrations/001_mcp_audit_event.sql` with an operator PostgreSQL connection
before deploying. The additive SQL is repeatable; this project does not yet have
a migration version runner. The existing schema bootstrap also recognizes the model.

`mcp_audit_event` records successful/failed bearer verification and tool start,
completion or failure. Authentication events are per verification, not unique logins.
Missing Authorization headers rejected before token verification are only visible
in HTTP logs. Invalid tool arguments rejected before dispatch do not produce tool
events. Authentication and tool events have separate request IDs; correlate using
user/token IDs and time, not a claimed transport-wide trace.

Tool summaries contain bounded paths, storage IDs/names, match categories,
download issuance statuses and scope statuses. They exclude search arguments,
matching text, signed URLs and credentials. At most 50 items per collection are
logged within a roughly 24 KiB budget; log_truncated marks omissions. Paths are
potentially sensitive. No audit MCP/HTTP endpoint is exposed: only trusted database
operators should query this table.

```sql
SELECT occurred_at, event, tool_name, error_code, result_summary
FROM mcp_audit_event
WHERE user_id = 3
ORDER BY occurred_at DESC, id DESC
LIMIT 50;
```

Recommended retention: 30 days. Until a scheduler is configured, run the
operator command periodically (it uses the same database credentials as `maru`):

```bash
maru admin prune-audit --days 30 --dry-run   # count first
maru admin prune-audit --days 30
```

Equivalent SQL for external schedulers:

```sql
DELETE FROM mcp_audit_event WHERE occurred_at < NOW() - INTERVAL '30 days';
```

Writes are best-effort with a one-second timeout; failures are logged without
exception details and do not deliberately fail the search. This is operational
telemetry, not a tamper-proof ledger. Completion means the server generated the
result, not that the client received/read it. URL issuance does not prove download.
The preexisting search.jsonl separately records search arguments; it is not redacted
by this new audit summary and requires the same operator-only access discipline.
