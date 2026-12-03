"""Best-effort bounded audit metadata, never tokens, URLs, arguments or text."""
import asyncio
import functools
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

from mcp.server.auth.middleware.auth_context import get_access_token
from maru_lang.core.relation_db.models.audit import McpAuditEvent

logger = logging.getLogger('maru.audit')


def summary(result):
    output = {'result_count': len(result.get('results', [])),
              'truncated': bool(result.get('truncated', False)), 'log_truncated': False}
    for key in ('result_kind', 'search_in', 'storage_id', 'storage_name'):
        if isinstance(result.get(key), str):
            output[key] = result[key][:256]
    for collection in ('results', 'storages'):
        items = result.get(collection, [])
        output[collection] = []
        for item in items[:50]:
            safe = {}
            for key in ('storage_id', 'storage_name', 'path', 'type', 'status', 'error_type'):
                if isinstance(item.get(key), str):
                    safe[key] = item[key][:512]
                    if len(item[key]) > 512:
                        output['log_truncated'] = True
            if isinstance(item.get('matched_in'), list):
                safe['matched_in'] = [v for v in item['matched_in'] if v in ('filename', 'content', 'exact_path')]
            if isinstance(item.get('download'), dict):
                safe['download_status'] = item['download'].get('status') if item['download'].get('status') in ('ready','unavailable') else 'unknown'
            if 'truncated' in item:
                safe['truncated'] = bool(item['truncated'])
            output[collection].append(safe)
            if len(json.dumps(output).encode()) > 24000:
                output[collection].pop()
                output['log_truncated'] = True
                break
        if len(output[collection]) < len(items):
            output['log_truncated'] = True
    return output


async def prune(days: int, *, dry_run: bool = False) -> dict:
    """Delete audit events older than ``days``; operators run this on a schedule."""
    if days < 1:
        raise ValueError('days must be at least 1')
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stale = McpAuditEvent.filter(occurred_at__lt=cutoff)
    matched = await stale.count()
    if not dry_run and matched:
        await stale.delete()
    return {'older_than_days': days, 'cutoff': cutoff.isoformat(),
            'matched': matched, 'deleted': 0 if dry_run else matched,
            'dry_run': dry_run}


async def record(event, **fields):
    try:
        await asyncio.wait_for(McpAuditEvent.create(event=event,
            request_id=fields.pop('request_id', uuid.uuid4().hex),
            result_summary=fields.pop('result_summary', {}), **fields), timeout=1)
    except Exception:
        logger.warning('MCP audit write failed; event=%s', event)


def identity():
    token = get_access_token()
    if token is None:
        return {}
    try:
        return {'user_id': int(token.subject),
                'api_token_id': int(token.client_id.removeprefix('maru-api-token-'))}
    except (TypeError, ValueError):
        return {}


def audit_tool(fn):
    @functools.wraps(fn)
    async def wrapped(*args, **kwargs):
        started = time.monotonic()
        who = identity()
        request_id = uuid.uuid4().hex
        await record('tool_started', request_id=request_id, tool_name=fn.__name__, **who)
        try:
            result = await fn(*args, **kwargs)
        except BaseException as exc:
            await record('tool_failed', request_id=request_id, tool_name=fn.__name__,
                         error_code=type(exc).__name__[:64], **who)
            raise
        await record('tool_completed', request_id=request_id, tool_name=fn.__name__,
                     duration_ms=round((time.monotonic()-started)*1000),
                     result_summary=summary(result), **who)
        return result
    return wrapped
