import tempfile
import unittest
from pathlib import Path
from maru_lang.services.extraction import source_bytes, source_stat, extract


class ExtractionTests(unittest.TestCase):
    def test_source_read_and_escape_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'source.docx').write_bytes(b'document')
            (root / 'link.docx').symlink_to(root / 'source.docx')
            raw, info = source_bytes(root, 'source.docx')
            self.assertEqual(raw, b'document')
            self.assertEqual((info.st_size, info.st_mtime_ns),
                             (8, (root / 'source.docx').stat().st_mtime_ns))
            # A stat-only lookup is what cache freshness checks use.
            self.assertEqual(source_stat(root, 'source.docx').st_size, 8)
            for path in ('../source.docx', '/tmp/file.docx', 'link.docx'):
                with self.assertRaises((ValueError, OSError)):
                    source_bytes(root, path)
                with self.assertRaises((ValueError, OSError)):
                    source_stat(root, path)

    def test_markdown_not_cached(self):
        with self.assertRaisesRegex(ValueError, 'text files need no cache'):
            extract(Path('/tmp'), 'test', 'file.md', Path('/tmp/cache'), Path('/tmp/parser'))
