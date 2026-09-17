import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from maru_lang.services.extraction_cache import lookup, publish_pointer
from maru_lang.services.unified_search import find
from maru_lang.services.search import RipgrepSearch


class CacheTests(unittest.TestCase):
    def test_search_maps_back_to_original_and_rejects_stale(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'source'; root.mkdir()
            cache = Path(d) / 'cache'
            original = root / 'report.pdf'; original.write_bytes(b'pdf placeholder')
            key = 'a' * 64
            target = cache / 'test' / key; target.mkdir(parents=True)
            text = b'uniqueneedle in extracted content'
            (target / 'content.md').write_bytes(text)
            (target / 'manifest.json').write_text(json.dumps({
                'source_sha256': hashlib.sha256(original.read_bytes()).hexdigest(),
                'content_sha256': hashlib.sha256(text).hexdigest(),
                'status': 'ready', 'parser': 'kordoc', 'version': '4.14.0'}))
            publish_pointer(cache, 'test', root, 'report.pdf', key)
            # Image-only candidates must not hide later document caches.
            for i in range(110):
                (root / f'a{i:03}.png').write_bytes(b'image')
            # Identical sources share one cache but must return both original paths.
            (root / 'second.pdf').write_bytes(original.read_bytes())
            publish_pointer(cache, 'test', root, 'second.pdf', key)
            result = find(RipgrepSearch(), root, query='uniqueneedle', extraction_root=cache, storage_id='test')
            self.assertEqual([x['path'] for x in result['results']], ['report.pdf', 'second.pdf'])
            self.assertFalse(result['truncated'])
            self.assertEqual(result['results'][0]['matches'][0]['location_source'], 'extracted_text')
            original.write_bytes(b'changed')
            self.assertEqual(lookup(cache, 'test', root, 'report.pdf')[0]['status'], 'stale')
