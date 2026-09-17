import tempfile
import unittest
from pathlib import Path
from maru_lang.services.search import RipgrepSearch
from maru_lang.services.unified_search import find


class PagingTests(unittest.TestCase):
    def test_search_beyond_ten_thousand_files(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for i in range(10001):
                (root / f'a{i:05}.bin').touch()
            (root / 'z-target.md').write_text('late_unique_content')
            r = find(RipgrepSearch(timeout_seconds=30), root, query='late_unique_content')
            self.assertFalse(r['partial'])
            self.assertEqual([x['path'] for x in r['results']], ['z-target.md'])

    def test_pages_no_missing_or_duplicates_and_query_binding(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for i in range(260):
                (root / f'{i:03}.md').write_text('needle')
            cursor = None
            paths = []
            for _ in range(20):
                r = find(RipgrepSearch(), root, query='needle', max_results=17, cursor=cursor)
                paths.extend(x['path'] for x in r['results'])
                cursor = r['next_cursor']
                if not cursor:
                    break
            self.assertEqual(paths, [f'{i:03}.md' for i in range(260)])
            first = find(RipgrepSearch(), root, query='needle', max_results=1)
            with self.assertRaises(ValueError):
                find(RipgrepSearch(), root, query='other', cursor=first['next_cursor'])
