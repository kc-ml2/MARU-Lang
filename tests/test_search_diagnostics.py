import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from maru_lang.services import search_diagnostics as diagnostics


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_failure_and_private_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "search.jsonl"
            with patch.dict(os.environ, {"MARU_SEARCH_LOG_PATH": str(path)}):
                diagnostics.configure()
                handler = next(h for h in diagnostics._logger.handlers
                               if isinstance(h, diagnostics.PrivateRotatingFileHandler)
                               and h.baseFilename == str(path))
                try:
                    @diagnostics.trace_search
                    async def search(name_glob="*report*", fail=False):
                        diagnostics.event("search_root_resolved", root="/example")
                        if fail:
                            raise ValueError("private document contents")
                        return {"results": [{"text": "private document contents"}],
                                "truncated": False}
                    await search()
                    with self.assertRaises(ValueError):
                        await search(fail=True)
                    text = path.read_text()
                    self.assertNotIn("private document contents", text)
                    rows = [json.loads(line) for line in text.splitlines()]
                    self.assertEqual(rows[1]["arguments"]["name_glob"], "*report*")
                    self.assertEqual(rows[1]["request_id"], rows[3]["request_id"])
                    self.assertEqual(rows[-1]["error_type"], "ValueError")
                    handler.doRollover()
                    diagnostics.event("rotation_test")
                    for file in Path(directory).iterdir():
                        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                finally:
                    diagnostics._logger.removeHandler(handler)
                    handler.close()
