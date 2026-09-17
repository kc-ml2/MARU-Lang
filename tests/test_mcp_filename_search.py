"""Contracts for the three user-scoped discovery tools."""
import shutil
import tempfile
import unittest
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from maru_lang.mcp_server import create_mcp_server
from maru_lang.services.search import RipgrepSearch
from maru_lang.services.unified_search import find


@unittest.skipUnless(shutil.which('rg'), 'ripgrep required')
class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_schema_search_and_authorization(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            name = unicodedata.normalize('NFD', '보고서-Report.md')
            (root / name).write_text('---\nTitle: Report\n---\nReport body')
            (root / 'hidden.pdf').write_text('Report should not be searched')
            server = create_mcp_server(SimpleNamespace(settings=SimpleNamespace(public_url='https://maru.example', filesystem_root=root), search=RipgrepSearch()))
            tools = await server.list_tools()
            self.assertEqual({t.name for t in tools}, {'browse_storage', 'find_storage'})
            for tool in tools:
                self.assertNotIn('team_id', tool.inputSchema['properties'])
                self.assertFalse(tool.inputSchema['additionalProperties'])
            storage = SimpleNamespace(id='test', name='Example', storage_type='external')
            with patch('maru_lang.mcp_server._request_user', new_callable=AsyncMock, return_value=SimpleNamespace(id=1)), patch('maru_lang.discovery_tools.select_storage', new_callable=AsyncMock, return_value=(storage, 1)), patch('maru_lang.discovery_tools.authorized_storage_root', new_callable=AsyncMock, return_value=root) as authorize:
                info = (root / name).stat()
                with patch('maru_lang.discovery_tools.create_download_url', new_callable=AsyncMock,
                           return_value={'size': info.st_size, 'modified_at_ns': info.st_mtime_ns,
                                         'url': 'https://example/download', 'url_expires_at': 'later'}):
                    _, result = await server.call_tool('find_storage', {'query': 'report', 'storage_id': 'test'})
                self.assertEqual(result['results'][0]['download']['status'], 'ready')
                self.assertEqual(len(result['results']), 1)
                entry = result['results'][0]
                self.assertNotIn('content', entry)
                self.assertNotIn('text', entry['matches'][0])
                self.assertEqual(entry['path'], name)
                self.assertEqual(entry['matched_in'], ['filename', 'content'])
                self.assertEqual(entry['storage_name'], 'Example')
                authorize.assert_awaited_once()
                with patch('maru_lang.discovery_tools.create_download_url', new_callable=AsyncMock,
                           side_effect=FileNotFoundError()):
                    _, exact = await server.call_tool('find_storage', {'file_path': name, 'storage_id': 'test', 'include_content': True})
                self.assertEqual(exact['results'][0]['matched_in'], ['exact_path'])
                self.assertEqual(exact['results'][0]['download']['status'], 'unavailable')
                self.assertEqual(exact['results'][0]['content']['status'], 'complete')
                self.assertEqual(exact['results'][0]['content']['text'], (root / name).read_text())
                with self.assertRaises(Exception):
                    await server.call_tool('find_storage', {'file_path': name, 'query': 'report', 'storage_id': 'test'})
                with self.assertRaises(Exception):
                    await server.call_tool('find_storage', {'query': 'report', 'team_id': 1})
            with patch('maru_lang.mcp_server._request_user', new_callable=AsyncMock, return_value=SimpleNamespace(id=1)), patch('maru_lang.discovery_tools.select_storage', new_callable=AsyncMock, side_effect=PermissionError('denied')):
                with self.assertRaises(Exception):
                    await server.call_tool('find_storage', {'query': 'report', 'storage_id': 'private'})

    async def test_file_budget_excerpt_and_uppercase_extension(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a.md').write_text('needle\n' * 10)
            (root / 'b.MD').write_text('가' * 1100 + 'needle' + '나' * 1100)
            result = find(RipgrepSearch(), root, query='needle', max_results=2)
            self.assertEqual(len(result['results']), 2)
            self.assertFalse(result['truncated'])
            self.assertEqual(len(result['results'][0]['matches']), 3)
            self.assertTrue(result['results'][0]['matches_truncated'])
            match = result['results'][1]['matches'][0]
            self.assertIn('needle', match['text'])
            self.assertEqual(match['byte_column'], 3301)
            self.assertGreater(match['excerpt_start_byte_column'], 1)
            self.assertTrue(match['text_truncated'])
            (root / 'c.txt').write_text('needle')
            limited = find(RipgrepSearch(), root, query='needle', max_results=2)
            self.assertTrue(limited['truncated'])

    async def test_literal_query_and_content_filters_intersect(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a[b]*?.md').write_text('needle')
            (root / 'other.pdf').write_text('needle')
            search = RipgrepSearch()
            r = find(search, root, query='[b]*?', search_in='filename')
            self.assertEqual(r['results'][0]['path'], 'a[b]*?.md')
            r = find(search, root, query='needle', search_in='content', include_globs=['*.pdf'])
            self.assertEqual(r['results'], [])
