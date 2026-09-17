"""Bounded live filename/content discovery; no document extraction or index."""
from pathlib import Path
import unicodedata
import time
import base64
import hashlib
import json
from contextlib import closing
from itertools import islice
from maru_lang.services.file_filters import file_metadata, accepts, validate_filters

from maru_lang.services.search import RipgrepSearch
from maru_lang.services.document_formats import is_extractable, EXTRACTION_EXTENSIONS

TEXT_GLOBS = ["*.md", "*.txt", "*.rst", "*.csv", "*.tsv", "*.json", "*.jsonl",
              "*.yaml", "*.yml", "*.toml", "*.xml", "*.html", "*.css", "*.py",
              "*.js", "*.ts", "*.tsx", "*.jsx", "*.sh", "*.sql", "*.log"]


def evidence(match: dict, query: str) -> dict:
    text = match['text']
    # ripgrep columns are UTF-8 byte offsets, not Python character indices.
    position = len(text.encode('utf-8')[:match['byte_column'] - 1].decode('utf-8', errors='replace'))
    start = max(0, position - 200)
    end = min(len(text), max(start + 1000, position + len(query)))
    return {'line': match['line'], 'byte_column': match['byte_column'],
            'text': text[start:end], 'text_truncated': start > 0 or end < len(text),
            'excerpt_start_byte_column': len(text[:start].encode('utf-8')) + 1}


def literal_glob(query: str) -> str:
    return "*" + "".join({"*": "[*]", "?": "[?]", "[": "[[]"}.get(c, c)
                         for c in query) + "*"


def _find_batch(search: RipgrepSearch, root: Path, *, query: str, search_in: str = "both",
         path: str = ".", case_sensitive: bool = False,
         include_globs: list[str] | None = None, exclude_globs: list[str] | None = None,
         max_results: int = 50, filters: dict | None = None,
         extraction_root: Path | None = None, storage_id: str | None = None,
         candidates=()) -> dict:
    if not query or len(query) > 1024:
        raise ValueError("query must contain 1..1024 characters")
    if search_in not in ("filename", "content", "both"):
        raise ValueError("Invalid search_in")
    if not 1 <= max_results <= 200:
        raise ValueError("max_results must be 1..200")
    common = dict(path=path, case_sensitive=case_sensitive,
                  include_globs=include_globs or (), exclude_globs=exclude_globs or ())
    filters = filters or validate_filters()
    metadata = {}
    truncated = False
    for item in ({'path': p} for p in candidates):
        try:
            info = file_metadata(root, item['path'])
        except (OSError, ValueError):
            truncated = True
            continue
        if accepts(item['path'], info, filters):
            metadata[item['path']] = info
    entries = {}
    if search_in in ("filename", "both"):
        needle = unicodedata.normalize('NFC', query)
        if not case_sensitive:
            needle = needle.casefold()
        for p in metadata:
            name = unicodedata.normalize('NFC', Path(p).name)
            if not case_sensitive:
                name = name.casefold()
            if needle in name:
                entries[p] = {'path': p, 'type': 'file', 'matched_in': ['filename'], 'matches': []}
    if search_in in ("content", "both"):
        result = search.search_text(root, query, max_files=max_results, matches_per_file=3, **common,
                                    text_only=True, candidate_paths=list(metadata))
        truncated |= result.truncated
        for match in result.results:
            entry = entries.setdefault(match["path"], {"path": match["path"], "type": "file",
                                                        "matched_in": [], "matches": []})
            if "content" not in entry["matched_in"]:
                entry["matched_in"].append("content")
            entry["matches"].append(evidence(match, query))
            if match.get('matches_truncated'):
                entry['matches_truncated'] = True
    extraction_counts = {}
    if search_in in ('content', 'both') and extraction_root is not None:
        from maru_lang.services.extraction_cache import lookup
        cache_sources = {}
        for p in metadata:
            if not is_extractable(p):
                continue
            state, content = lookup(extraction_root, storage_id, root, p)
            status = state['status']
            extraction_counts[status] = extraction_counts.get(status, 0) + 1
            if status != 'ready' or content is None:
                continue
            relative = content.relative_to(extraction_root).as_posix()
            cache_sources.setdefault(relative, []).append((p, state))
        if cache_sources:
            found = search.search_text(extraction_root, query, case_sensitive=case_sensitive,
                                       text_only=True, candidate_paths=sorted(cache_sources),
                                       max_files=max_results, matches_per_file=3)
            truncated |= found.truncated
            for match in found.results:
                for p, state in cache_sources[match['path']]:
                    entry = entries.setdefault(p, {'path': p, 'type': 'file', 'matched_in': [], 'matches': []})
                    if 'content' not in entry['matched_in']:
                        entry['matched_in'].append('content')
                    entry['extraction'] = state
                    entry['matches'].append({'line': match['line'], 'byte_column': match['byte_column'],
                                             'location_source': 'extracted_text'})
                    if match.get('matches_truncated'):
                        entry['matches_truncated'] = True
    ordered = [{**entries[p], **metadata[p]} for p in sorted(entries)]
    return {"results": ordered[:max_results],
            "truncated": truncated or len(ordered) > max_results,
            "content_scope": {"backend": "ripgrep", "include_extensions": TEXT_GLOBS,
                              "document_extraction": extraction_root is not None,
                              "extraction_statuses": extraction_counts,
                              "extraction_extensions": sorted(EXTRACTION_EXTENSIONS),
                              "ocr_on_search": False,
                              "includes_frontmatter": True},
            "search_in": search_in}


def find(search: RipgrepSearch, root: Path, *, query: str, search_in: str = 'both',
         path: str = '.', case_sensitive: bool = False, include_globs=None,
         exclude_globs=None, max_results: int = 50, filters=None,
         extraction_root=None, storage_id=None, cursor: str | None = None) -> dict:
    if not query or len(query) > 1024 or not 1 <= max_results <= 200:
        raise ValueError('Invalid query or result limit')
    if search_in not in ('filename', 'content', 'both'):
        raise ValueError('Invalid search_in')
    options = dict(query=query, search_in=search_in, path=path, case_sensitive=case_sensitive,
                   include_globs=include_globs, exclude_globs=exclude_globs, filters=filters,
                   storage_id=storage_id, root=str(root.resolve()))
    fingerprint = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()
    after = ''
    if cursor:
        try:
            if len(cursor) > 16000:
                raise ValueError()
            decoded = json.loads(base64.urlsafe_b64decode(cursor))
            if decoded['query'] != fingerprint or not isinstance(decoded['after'], str):
                raise ValueError()
            after = decoded['after']
        except Exception:
            raise ValueError('Invalid cursor or changed search conditions') from None
    rows = []
    counts = {}
    last = after
    partial = False
    reason = None
    scope = None
    scanned = 0
    deadline = time.monotonic() + 20
    with closing(search.iter_files(root, path=path, include_globs=include_globs or (),
                                   exclude_globs=exclude_globs or ())) as paths:
        pending = (p for p in paths if p > after)
        while True:
            batch = []
            try:
                batch = list(islice(pending, 128))
            except TimeoutError:
                partial, reason = True, 'enumeration_timeout'
                break
            if not batch:
                break
            if time.monotonic() >= deadline:
                partial, reason = True, 'time_budget'
                break
            try:
                result = _find_batch(search, root, query=query, search_in=search_in,
                    path=path, case_sensitive=case_sensitive, include_globs=include_globs,
                    exclude_globs=exclude_globs, filters=filters, max_results=200,
                    extraction_root=extraction_root, storage_id=storage_id, candidates=batch)
            except (TimeoutError, OSError, RuntimeError):
                partial, reason = True, 'batch_failed'
                break
            scope = result['content_scope']
            for state, count in scope['extraction_statuses'].items():
                counts[state] = counts.get(state, 0) + count
            # Never advance over a batch whose search was incomplete.
            if result['truncated']:
                partial, reason = True, 'batch_incomplete'
                break
            available = max_results - len(rows)
            hits = result['results']
            if len(hits) > available:
                rows.extend(hits[:available])
                last = rows[-1]['path']
                partial, reason = True, 'result_limit'
                break
            rows.extend(hits)
            last = batch[-1]
            scanned += len(batch)
            if len(rows) == max_results:
                # Peek to avoid claiming truncation at an exact boundary.
                try:
                    has_more = next(pending, None) is not None
                except TimeoutError:
                    has_more = True
                partial = has_more
                reason = 'result_limit' if has_more else None
                break
    if scope is None:
        scope = {'backend': 'ripgrep', 'document_extraction': extraction_root is not None,
                 'include_extensions': TEXT_GLOBS, 'ocr_on_search': False}
    scope['extraction_statuses'] = counts
    next_cursor = (base64.urlsafe_b64encode(json.dumps({'query': fingerprint, 'after': last}).encode()).decode()
                   if partial else None)
    return {'results': rows, 'truncated': partial, 'partial': partial,
            'next_cursor': next_cursor, 'partial_reason': reason,
            'scanned_files': scanned, 'content_scope': scope, 'search_in': search_in}
