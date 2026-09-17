import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

from maru_lang.services.metadata_index import parse_frontmatter, scan, snapshot_status
from maru_lang.mcp_server import create_mcp_server


class ExtractionTests(unittest.TestCase):
    def test_snapshot_statuses(self):
        from datetime import datetime, timezone
        root = Path('/example')
        self.assertEqual(snapshot_status(None, root)['status'], 'not_indexed')
        snapshot = SimpleNamespace(root='/old', indexed_at=datetime.now(timezone.utc), summary={'ok': 3})
        self.assertEqual(snapshot_status(snapshot, root)['status'], 'root_changed')
        snapshot.root = str(root)
        self.assertEqual(snapshot_status(snapshot, root)['status'], 'ready')
        self.assertEqual(snapshot_status(snapshot, root)['indexed_files'], 3)

    def test_types_and_no_body(self):
        status, data = parse_frontmatter(b'---\nStatus: Active\nempty: null\ntags: [a, b]\n---\nsecret body')
        self.assertEqual(status, 'ok')
        self.assertEqual(data, {'Status': 'Active', 'empty': None, 'tags': ['a', 'b']})
        self.assertEqual(parse_frontmatter(b'plain text')[0], 'absent')
        self.assertEqual(parse_frontmatter(b'---\nno closing')[0], 'invalid')

    def test_aliases_and_deep_yaml_rejected(self):
        self.assertEqual(parse_frontmatter(b'---\na: &a [1]\nb: *a\n---')[0], 'invalid')
        self.assertEqual(parse_frontmatter(('---\na: ' + '[' * 20 + '1' + ']' * 20 + '\n---').encode())[0], 'invalid')

    def test_scan_preserves_paths_and_skips_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'report.md').write_text('---\nTitle: Report\n---\nbody')
            (root / 'bad.md').write_text('---\nx: [\n---')
            (root / 'other.pdf').write_bytes(b'pdf')
            (root / 'link.md').symlink_to(root / 'report.md')
            rows = {r['path']: r for r in scan(root)}
            self.assertEqual(set(rows), {'report.md', 'bad.md', 'other.pdf'})
            self.assertEqual(rows['report.md']['metadata'], {'Title': 'Report'})
            self.assertEqual(rows['bad.md']['status'], 'invalid')
            self.assertEqual(rows['other.pdf']['status'], 'unsupported')
