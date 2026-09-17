"""All-or-nothing UTF-8 content reads with descriptor-based symlink protection."""
import fnmatch
import os
import stat
from pathlib import PurePosixPath
from maru_lang.services.unified_search import TEXT_GLOBS

FILE_CONTENT_LIMIT = 256 * 1024
RESPONSE_CONTENT_LIMIT = 1024 * 1024


def read_content(root, entry, remaining):
    path = PurePosixPath(entry['path'])
    base = {'source': 'original_text'}
    if path.is_absolute() or '..' in path.parts or not path.parts:
        return {**base, 'status': 'unavailable'}, 0
    if not any(fnmatch.fnmatchcase(path.name.casefold(), g) for g in TEXT_GLOBS):
        return {'status': 'unsupported'}, 0
    fd = None
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for part in path.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                return {**base, 'status': 'unavailable'}, 0
            size = before.st_size
            base['size_bytes'] = size
            if (size, before.st_mtime_ns) != (entry['size'], entry['modified_at_ns']):
                return {**base, 'status': 'file_changed'}, 0
            if size > FILE_CONTENT_LIMIT:
                return {**base, 'status': 'too_large'}, 0
            if size > remaining:
                return {**base, 'status': 'response_budget_exceeded'}, 0
            data = stream.read(min(FILE_CONTENT_LIMIT, remaining) + 1)
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns) or len(data) != size:
                return {**base, 'status': 'file_changed'}, 0
            try:
                text = data.decode('utf-8')
            except UnicodeDecodeError:
                return {**base, 'status': 'unsupported_encoding'}, 0
            if '\x00' in text:
                return {**base, 'status': 'binary'}, 0
            return {**base, 'status': 'complete', 'text': text}, len(data)
    except (OSError, ValueError):
        return {**base, 'status': 'unavailable'}, 0
    finally:
        if fd is not None:
            os.close(fd)
