"""Bounded frontmatter extraction and PostgreSQL-only discovery queries."""
from __future__ import annotations

import asyncio
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml
from tortoise import connections
from tortoise.transactions import in_transaction

from maru_lang.core.relation_db.models.documents import SourceStorage
from maru_lang.core.relation_db.models.metadata import MetadataEntry, MetadataSnapshot
from maru_lang.utils.file_storage import get_storage_dir

MAX_HEADER = 64 * 1024
MAX_FILES = 100_000


def parse_frontmatter(raw: bytes) -> tuple[str, dict]:
    text = raw.decode("utf-8-sig")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return "absent", {}
    end = next((i for i in range(1, len(lines)) if lines[i].strip() in ("---", "...")), None)
    if end is None:
        return "invalid", {}
    header = "\n".join(lines[1:end])
    # Reject aliases and excessive structure before constructing untrusted YAML.
    depth = count = 0
    for event in yaml.parse(header, Loader=yaml.SafeLoader):
        count += 1
        if isinstance(event, yaml.AliasEvent) or count > 4096:
            return "invalid", {}
        if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
            depth += 1
        elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            depth -= 1
        if depth > 16:
            return "invalid", {}
    data = yaml.safe_load(header)
    if data is None:
        return "ok", {}
    if not isinstance(data, dict) or any(not isinstance(k, str) for k in data):
        return "invalid", {}
    data = json.loads(json.dumps(data, default=str, allow_nan=False))
    return "ok", data


def read_entry(root: Path, relative: Path) -> dict:
    # Walk using directory descriptors: no symlinks, including intermediate components.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, "rb") as stream:
            import stat
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError("not a regular file")
            if relative.suffix.lower() == ".md":
                try:
                    raw = stream.read(MAX_HEADER)
                    # Decode only the header, not a possibly split UTF-8 body character.
                    lines = raw.splitlines(keepends=True)
                    end = next((i for i in range(1, len(lines))
                                if lines[i].strip() in (b"---", b"...")), None)
                    header = b"".join(lines[:end + 1]) if end is not None else raw
                    status, metadata = parse_frontmatter(header)
                except (ValueError, yaml.YAMLError, RecursionError):
                    status, metadata = "invalid", {}
            else:
                status, metadata = "unsupported", {}
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                status, metadata = "changed_during_read", {}
            return dict(path=relative.as_posix(), size=after.st_size,
                        modified_at_ns=after.st_mtime_ns, status=status, metadata=metadata)
    finally:
        os.close(fd)


def scan(root: Path) -> list[dict]:
    entries = []
    def fail(error):
        raise error
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        dirs[:] = sorted(d for d in dirs if not (Path(directory) / d).is_symlink())
        for name in sorted(files):
            path = Path(directory) / name
            if path.is_symlink():
                continue
            if len(entries) >= MAX_FILES:
                raise ValueError("File budget exceeded; previous snapshot preserved")
            # I/O failures abort publication rather than removing unseen files.
            entries.append(read_entry(root, path.relative_to(root)))
    return entries


async def sync_metadata(filesystem_root: Path, storage_id: str) -> dict:
    db = connections.get("default")
    if db.capabilities.dialect != "postgres":
        raise ValueError("Metadata indexing requires PostgreSQL")
    async with in_transaction() as transaction:
        # Serialize operator syncs and root changes for this storage.
        storage = await SourceStorage.filter(id=storage_id).using_db(transaction).select_for_update().get()
        root = get_storage_dir(filesystem_root, storage).resolve(strict=True)
        entries = await asyncio.to_thread(scan, root)
        summary = dict(Counter(e["status"] for e in entries))
        await MetadataEntry.filter(storage_id=storage_id).using_db(transaction).delete()
        if entries:
            await MetadataEntry.bulk_create(
                [MetadataEntry(storage_id=storage_id, **e) for e in entries],
                batch_size=200, using_db=transaction)
        await MetadataSnapshot.update_or_create(
            storage_id=storage_id, defaults={"root": str(root),
                "indexed_at": datetime.now(timezone.utc), "summary": summary},
            using_db=transaction)
    return {"storage_id": storage_id, "files": len(entries), "statuses": summary}


def snapshot_status(snapshot, root: Path) -> dict:
    if snapshot is None:
        return {"status": "not_indexed"}
    if snapshot.root != str(root):
        return {"status": "root_changed"}
    return {"status": "ready", "indexed_at": snapshot.indexed_at.isoformat(),
            "indexed_files": sum(snapshot.summary.values()), "statuses": snapshot.summary}


async def query_metadata(root: Path, storage_id: str, *, action: str,
                         field: str | None = None, operator: str = "exists",
                         value: str | None = None, limit: int = 100,
                         offset: int = 0, index_version: str | None = None) -> dict:
    if not 1 <= limit <= 200 or not 0 <= offset <= 100_000:
        raise ValueError("limit must be 1..200 and offset 0..100000")
    if offset > 0 and not index_version:
        raise ValueError("index_version from the previous page is required when offset > 0")
    if action not in ("fields", "values", "find"):
        raise ValueError("Unknown metadata action")
    if action != "fields" and (not field or len(field) > 256):
        raise ValueError("A field of at most 256 characters is required")
    if operator not in ("exists", "equals", "contains"):
        raise ValueError("Unsupported operator")
    if action == "find" and operator != "exists" and (value is None or len(value) > 1024):
        raise ValueError("A value of at most 1024 characters is required")
    db = connections.get("default")
    if db.capabilities.dialect != "postgres":
        raise ValueError("Metadata discovery requires PostgreSQL")
    async with in_transaction() as tx:
        await tx.execute_query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot = await MetadataSnapshot.filter(storage_id=storage_id).using_db(tx).first()
        status = snapshot_status(snapshot, root)["status"]
        if status != "ready":
            return {"result_kind": "entries" if action == "find" else "metadata_" + action,
                    "index_status": status, "query_executed": False,
                    "message": ("No metadata index exists for the selected storage. "
                                if status == "not_indexed" else
                                "The storage root changed; its metadata index must be rebuilt. ")
                               + "No automatic indexing job is implied. Verify the storage "
                                 "with list_storages; an operator must refresh the index if needed.",
                    "results": [], "truncated": False}
        # indexed_at is published atomically with entries under a per-storage lock.
        version = snapshot.indexed_at.isoformat()
        if index_version is not None and index_version != version:
            return {"result_kind": "entries" if action == "find" else "metadata_" + action,
                    "index_status": "version_changed", "query_executed": False,
                    "index_version": version, "results": [], "truncated": False,
                    "message": "The index changed. Restart at offset 0 without index_version; "
                               "do not combine these pages with the previous snapshot."}
        await tx.execute_query("SET LOCAL statement_timeout = '5s'")
        args = [storage_id]
        if action == "fields":
            sql = """WITH types AS (
                       SELECT f.key AS field, jsonb_typeof(f.value) AS value_type,
                              count(*) AS count
                       FROM metadata_entry e CROSS JOIN LATERAL jsonb_each(e.metadata) f
                       WHERE e.storage_id=$1 AND e.status='ok'
                       GROUP BY f.key, jsonb_typeof(f.value)
                     )
                     SELECT field, sum(count)::bigint AS present_count,
                            coalesce(sum(count) FILTER (WHERE value_type='null'), 0)::bigint AS null_count,
                            jsonb_object_agg(value_type, count) AS type_counts,
                            count(*) OVER () AS total_fields
                     FROM types GROUP BY field ORDER BY field COLLATE "C"
                     """
        elif action == "values":
            args.append(field)
            sql = """SELECT metadata->$2 AS value, count(*) AS count FROM metadata_entry
                     WHERE storage_id=$1 AND status='ok' AND metadata ? $2
                     GROUP BY metadata->$2 ORDER BY count DESC, (metadata->$2)::text COLLATE "C"
                     """
        else:
            args.append(field)
            condition = "metadata ? $2"
            if operator == "equals":
                args.append(json.dumps(value))
                condition += " AND metadata->$2 = $3::jsonb"
            elif operator == "contains":
                args.append(value)
                condition += " AND jsonb_typeof(metadata->$2)='string' AND strpos(metadata->>$2, $3)>0"
            sql = ("SELECT path, size, modified_at_ns, metadata->$2 AS matched_value "
                   "FROM metadata_entry WHERE storage_id=$1 AND status='ok' AND "
                   + condition + ' ORDER BY path COLLATE "C"')
        args.extend([limit + 1, offset])
        rows = await tx.execute_query_dict(sql + f" LIMIT ${len(args)-1} OFFSET ${len(args)}", args)
        truncated = len(rows) > limit
        rows = rows[:limit]
        if action == "fields":
            for row in rows:
                if isinstance(row["type_counts"], str):
                    row["type_counts"] = json.loads(row["type_counts"])
        # Bound metadata values independently of the file/header budget.
        for row in rows:
            for key in ("value", "matched_value"):
                if key in row:
                    encoded = row[key]
                    if isinstance(encoded, str):
                        try:
                            row[key] = json.loads(encoded)
                        except ValueError:
                            pass
                    if len(json.dumps(row[key], ensure_ascii=False)) > 1024:
                        row[key] = None
                        row[key + "_omitted"] = True
            if action == "find":
                row["type"] = "file"
        return {"result_kind": "entries" if action == "find" else "metadata_" + action,
                "index_status": "ready", "query_executed": True,
                "index_version": version,
                "indexed_at": snapshot.indexed_at.isoformat(),
                "statuses": snapshot.summary, "results": rows, "truncated": truncated,
                "next_offset": offset + limit if truncated else None}
