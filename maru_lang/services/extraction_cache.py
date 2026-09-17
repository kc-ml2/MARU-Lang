"""Private source-to-cache pointers; verify source and extracted bytes before use."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from maru_lang.services.extraction import source_bytes, MAX_OUTPUT
from maru_lang.services.document_formats import is_extractable, IMAGE_EXTENSIONS


def cache_root(filesystem_root):
    return Path(filesystem_root) / 'cache' / 'extracted'


def pointer_path(cache, storage_id, root, path):
    identity = str(root.resolve()) + '\0' + Path(path).as_posix()
    return cache / storage_id / 'sources' / (hashlib.sha256(identity.encode()).hexdigest() + '.json')


def publish_pointer(cache, storage_id, root, path, key):
    target = pointer_path(cache, storage_id, root, path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump({'cache_key': key}, f)
        os.replace(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)


def lookup(cache, storage_id, root, path):
    if not is_extractable(path):
        return {'status': 'unsupported'}, None
    if Path(path).suffix.lower() in IMAGE_EXTENSIONS:
        return {'status': 'needs_ocr'}, None
    pointer = pointer_path(cache, storage_id, root, path)
    if not pointer.exists():
        return {'status': 'not_extracted'}, None
    try:
        key = json.loads(pointer.read_text())['cache_key']
        if len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
            raise ValueError('Invalid key')
        directory = cache / storage_id / key
        manifest = json.loads((directory / 'manifest.json').read_text())
        if hashlib.sha256(source_bytes(root, path)).hexdigest() != manifest['source_sha256']:
            return {'status': 'stale'}, None
        content = directory / 'content.md'
        if content.stat().st_size > MAX_OUTPUT:
            raise ValueError('Cache exceeds budget')
        raw = content.read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest['content_sha256']:
            raise ValueError('Cache hash mismatch')
        raw.decode('utf-8')
        status = manifest['status']
        # A nonempty Markdown image reference is not evidence of extracted body text.
        if 'NEEDS_OCR' in manifest.get('warnings', []):
            status = 'needs_ocr'
        return {'status': status, 'warning_count': len(manifest.get('warnings', [])),
                'ocr_low_confidence': 'OCR_LOW_CONF' in manifest.get('warnings', []),
                'parser': manifest['parser'],
                'parser_version': manifest['version'],
                'ocr_enabled': bool(manifest.get('options', {}).get('ocr', False)),
                'source': 'extracted_text'}, content
    except (OSError, ValueError, KeyError, TypeError):
        return {'status': 'unavailable'}, None
