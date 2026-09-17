"""Explicit filesystem filters, unrelated to document/frontmatter dates."""
from datetime import datetime, timezone
from pathlib import Path
import stat
from maru_lang.services.filesystem import resolve_within


def timestamp_ns(value):
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Modification timestamps require an explicit timezone')
    delta = parsed.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (delta.days * 86400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1000


def validate_filters(extensions=None, modified_from=None, modified_before=None,
                     min_size_bytes=None, max_size_bytes=None):
    start, end = timestamp_ns(modified_from), timestamp_ns(modified_before)
    if start is not None and end is not None and start >= end:
        raise ValueError('modified_from must precede modified_before')
    if any(x is not None and x < 0 for x in (min_size_bytes, max_size_bytes)):
        raise ValueError('File sizes must be nonnegative')
    if min_size_bytes is not None and max_size_bytes is not None and min_size_bytes > max_size_bytes:
        raise ValueError('min_size_bytes exceeds max_size_bytes')
    if extensions is not None and (not extensions or any(
            not x.startswith('.') or len(x) < 2 or any(c in x for c in '/\\*?[]') for x in extensions)):
        raise ValueError('extensions must be nonempty literal suffixes such as .md')
    return dict(extensions=extensions, start=start, end=end,
                minimum=min_size_bytes, maximum=max_size_bytes)


def file_metadata(root, path):
    unresolved = root / path
    if unresolved.is_symlink():
        raise ValueError('Symlink files are not downloadable')
    target = resolve_within(root, path)
    info = target.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Not a regular file')
    return {'size': info.st_size, 'modified_at_ns': info.st_mtime_ns,
            'modified_at': datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()}


def accepts(path, metadata, filters):
    return ((filters['extensions'] is None or Path(path).suffix.casefold() in
             {x.casefold() for x in filters['extensions']})
            and (filters['start'] is None or metadata['modified_at_ns'] >= filters['start'])
            and (filters['end'] is None or metadata['modified_at_ns'] < filters['end'])
            and (filters['minimum'] is None or metadata['size'] >= filters['minimum'])
            and (filters['maximum'] is None or metadata['size'] <= filters['maximum']))
