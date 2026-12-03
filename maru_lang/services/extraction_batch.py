"""Sequential operator batches with a process lock and bounded source discovery."""
import asyncio
from contextlib import closing
from collections import Counter
import fcntl
import json
import os
from pathlib import Path

from maru_lang.services.document_formats import is_extractable
from maru_lang.services.extraction import extract
from maru_lang.services.extraction_cache import cache_root, publish_pointer
from maru_lang.services.search import RipgrepSearch
from maru_lang.utils.file_storage import get_storage_dir

# Bound one operator batch without keeping every path of a huge storage in
# memory. The cap matches the metadata index budget and is reported, not hidden.
MAX_CANDIDATES = 100_000


def process_storage(settings, storage, package, *, dry_run=False, ocr=False):
    root = get_storage_dir(settings.filesystem_root, storage).resolve(strict=True)
    cache = cache_root(settings.filesystem_root)
    # The enclosing shared root must never expose internal cache files.
    if root == cache or root in cache.parents or cache in root.parents:
        raise ValueError('Source overlaps extraction cache')
    paths = []
    truncated = False
    with closing(RipgrepSearch(settings.ripgrep_path).iter_files(root)) as candidates:
        for path in candidates:
            if not is_extractable(path):
                continue
            if len(paths) >= MAX_CANDIDATES:
                truncated = True
                print(json.dumps({'event': 'extraction_candidate_budget_reached',
                                  'storage_id': storage.id, 'limit': MAX_CANDIDATES}),
                      flush=True)
                break
            paths.append(path)
    counts = Counter()
    reused = 0
    for path in paths:
        if dry_run:
            counts['eligible'] += 1
            continue
        try:
            # OCR is PDF-only; other parser formats still run normally.
            result = extract(root, storage.id, path, cache, package,
                             ocr and Path(path).suffix.lower() == '.pdf')
            counts[result['status']] += 1
            reused += int(result.get('reused', False))
            if result['status'] in ('ready', 'no_text', 'needs_ocr') and 'cache_key' in result:
                publish_pointer(cache, storage.id, root, path, result['cache_key'],
                                size=result.get('source_size'),
                                modified_at_ns=result.get('source_modified_at_ns'))
        except Exception as exc:
            counts['failed'] += 1
            # Never emit parser output or raw exception messages.
            print(json.dumps({'event': 'extraction_file_failed', 'storage_id': storage.id,
                              'error_type': type(exc).__name__}), flush=True)
    return {'storage_id': storage.id, 'name': storage.name, 'candidate_count': len(paths),
            'statuses': dict(counts), 'reused': reused, 'truncated': truncated}


async def extract_storages(settings, storages, package, *, dry_run=False, ocr=False):
    cache = cache_root(settings.filesystem_root)
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(cache / '.batch.lock', os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'status': 'already_running', 'results': []}
        rows = []
        for storage in storages:
            try:
                row = await asyncio.to_thread(process_storage, settings, storage, package,
                                               dry_run=dry_run, ocr=ocr)
            except Exception as exc:
                row = {'storage_id': storage.id, 'status': 'failed', 'error_type': type(exc).__name__}
            rows.append(row)
            print(json.dumps({'event': 'extraction_storage_completed', **row}, ensure_ascii=False), flush=True)
        return {'status': 'completed', 'dry_run': dry_run, 'results': rows}
    finally:
        os.close(fd)
