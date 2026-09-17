import tempfile
import unittest
from pathlib import Path
from maru_lang.services.extraction import source_bytes, extract


class ExtractionTests(unittest.TestCase):
    def test_source_read_and_escape_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'source.docx').write_bytes(b'document')
            (root / 'link.docx').symlink_to(root / 'source.docx')
            self.assertEqual(source_bytes(root, 'source.docx'), b'document')
            for path in ('../source.docx', '/tmp/file.docx', 'link.docx'):
                with self.assertRaises((ValueError, OSError)):
                    source_bytes(root, path)

    def test_markdown_not_cached(self):
        with self.assertRaisesRegex(ValueError, 'text files need no cache'):
            extract(Path('/tmp'), 'test', 'file.md', Path('/tmp/cache'), Path('/tmp/parser'))
