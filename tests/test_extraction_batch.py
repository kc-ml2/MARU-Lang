import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from maru_lang.services.extraction_batch import process_storage


class BatchTests(unittest.TestCase):
    def test_dry_run_and_continue_after_failure(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'source'; root.mkdir()
            for name in ('a.pdf', 'b.docx', 'c.md'):
                (root / name).write_text('example')
            settings = SimpleNamespace(filesystem_root=Path(d)/'managed', ripgrep_path=None)
            storage = SimpleNamespace(id='test', name='Example')
            with patch('maru_lang.services.extraction_batch.get_storage_dir', return_value=root), patch('maru_lang.services.extraction_batch.extract') as parse:
                dry = process_storage(settings, storage, None, dry_run=True)
                self.assertEqual(dry['candidate_count'], 2)
                parse.assert_not_called()
                parse.side_effect = [ValueError('private'), {'status': 'no_text'}]
                result = process_storage(settings, storage, Path('/parser'))
                self.assertEqual(result['statuses'], {'failed': 1, 'no_text': 1})
