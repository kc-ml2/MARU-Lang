import os
import tempfile
import unittest
from pathlib import Path
from maru_lang.services.file_filters import validate_filters, file_metadata, accepts
from maru_lang.services.unified_search import find
from maru_lang.services.search import RipgrepSearch


class FilterTests(unittest.TestCase):
    def test_validation(self):
        for args in ({'modified_from': '2026-01-01'}, {'min_size_bytes': -1},
                     {'min_size_bytes': 3, 'max_size_bytes': 2}, {'extensions': ['*.md']},
                     {'modified_from': '2026-02-01T00:00:00Z', 'modified_before': '2026-01-01T00:00:00Z'}):
            with self.assertRaises(ValueError):
                validate_filters(**args)

    def test_filters_before_limit_and_time_boundaries(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'a-report.md').write_text('report')
            (root / 'z-report.txt').write_text('report valid')
            os.utime(root / 'z-report.txt', ns=(1_000_000_000, 1_000_000_000))
            filters = validate_filters(extensions=['.TXT'], min_size_bytes=10,
                                       modified_from='1970-01-01T00:00:01Z',
                                       modified_before='1970-01-01T00:00:02Z')
            result = find(RipgrepSearch(), root, query='report', max_results=1, filters=filters)
            self.assertEqual([r['path'] for r in result['results']], ['z-report.txt'])
            filters = validate_filters(modified_before='1970-01-01T00:00:01Z')
            self.assertFalse(accepts('z-report.txt', file_metadata(root, 'z-report.txt'), filters))
