"""Opt-in real parser integration; synthetic DOCX never touches production files."""
import os
from pathlib import Path
import tempfile
import unittest
import zipfile
from maru_lang.services.extraction import extract
from maru_lang.services.extraction_cache import lookup, publish_pointer


@unittest.skipUnless(os.environ.get('MARU_TEST_KORDOC_PACKAGE'), 'Set MARU_TEST_KORDOC_PACKAGE for real parser test')
class KordocIntegrationTests(unittest.TestCase):
    def test_paragraph_table_reuse_and_stale(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'source'; root.mkdir()
            cache = Path(d) / 'cache'
            source = root / 'sample.docx'
            with zipfile.ZipFile(source, 'w') as z:
                z.writestr('[Content_Types].xml', '''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>''')
                z.writestr('_rels/.rels', '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>''')
                z.writestr('word/document.xml', '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>본문 검증 paragraph-marker</w:t></w:r></w:p><w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/></w:tblGrid><w:tr><w:tc><w:p><w:r><w:t>항목</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>table-marker</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:sectPr/></w:body></w:document>''')
            package = Path(os.environ['MARU_TEST_KORDOC_PACKAGE'])
            result = extract(root, 'test', source.name, cache, package)
            self.assertEqual(result['status'], 'ready')
            publish_pointer(cache, 'test', root, source.name, result['cache_key'])
            state, content = lookup(cache, 'test', root, source.name)
            text = content.read_text()
            for marker in ('본문 검증', 'paragraph-marker', '항목', 'table-marker'):
                self.assertIn(marker, text)
            self.assertTrue(extract(root, 'test', source.name, cache, package)['reused'])
            source.write_bytes(b'changed original')
            self.assertEqual(lookup(cache, 'test', root, source.name)[0]['status'], 'stale')
