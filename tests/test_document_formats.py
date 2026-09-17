import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from maru_lang.services.document_formats import is_extractable
from maru_lang.services.extraction import extract
from maru_lang.services.extraction_cache import lookup


class DocumentFormatTests(unittest.TestCase):
    def test_supported_extensions(self):
        for extension in ('pdf','docx','xls','xlsx','hwp','hwpx','hwpml','png','jpg','jpeg','webp'):
            self.assertTrue(is_extractable('report.' + extension.upper()))
        for extension in ('md','txt','pptx','doc','gif','zip'):
            self.assertFalse(is_extractable('report.' + extension))

    def test_images_do_not_invoke_implicit_ocr(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'image.png').write_bytes(b'placeholder')
            with patch('maru_lang.services.extraction.run_parser') as run:
                result = extract(root, 'test', 'image.png', root / 'cache', root / 'parser')
                self.assertEqual(result['status'], 'needs_ocr')
                run.assert_not_called()
            state, path = lookup(root / 'cache', 'test', root, 'image.png')
            self.assertEqual(state['status'], 'needs_ocr')
            self.assertIsNone(path)

    def test_new_document_formats_are_not_unsupported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for extension in ('xls', 'xlsx', 'hwp', 'hwpx', 'hwpml'):
                self.assertEqual(lookup(root / 'cache', 'test', root,
                                       'report.' + extension)[0]['status'], 'not_extracted')
