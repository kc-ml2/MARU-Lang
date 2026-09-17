import tempfile
import unittest
from pathlib import Path
from maru_lang.services.file_content import read_content, FILE_CONTENT_LIMIT
from maru_lang.services.file_filters import file_metadata


class ContentTests(unittest.TestCase):
    def test_complete_and_statuses(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            p = root / 'note.MD'
            p.write_bytes('---\r\n제목: 보고서\r\n---\r\nbody'.encode())
            entry = {'path': p.name, **file_metadata(root, p.name)}
            result, used = read_content(root, entry, FILE_CONTENT_LIMIT)
            self.assertEqual(result['text'].encode(), p.read_bytes())
            self.assertEqual(result['status'], 'complete')
            self.assertEqual(used, p.stat().st_size)
            self.assertEqual(read_content(root, entry, 1)[0]['status'], 'response_budget_exceeded')
            p.write_bytes(b'x' * (FILE_CONTENT_LIMIT + 1))
            self.assertEqual(read_content(root, entry, FILE_CONTENT_LIMIT)[0]['status'], 'file_changed')
            entry.update(file_metadata(root, p.name))
            self.assertEqual(read_content(root, entry, FILE_CONTENT_LIMIT)[0]['status'], 'too_large')
            for data, status in [(b'\xff', 'unsupported_encoding'), (b'a\x00', 'binary'), (b'', 'complete')]:
                p.write_bytes(data)
                entry.update(file_metadata(root, p.name))
                self.assertEqual(read_content(root, entry, FILE_CONTENT_LIMIT)[0]['status'], status)
            self.assertEqual(read_content(root, {'path': 'x.pdf'}, 100)[0]['status'], 'unsupported')

    def test_symlink_components_and_traversal_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'real').mkdir()
            (root / 'real' / 'a.md').write_text('secret')
            (root / 'link').symlink_to(root / 'real', target_is_directory=True)
            (root / 'a.md').symlink_to(root / 'real' / 'a.md')
            for path in ['link/a.md', 'a.md', '../a.md', '/tmp/a.md']:
                result, used = read_content(root, {'path': path, 'size': 6, 'modified_at_ns': 0}, 100)
                self.assertEqual(result['status'], 'unavailable')
                self.assertNotIn('text', result)
                self.assertEqual(used, 0)
