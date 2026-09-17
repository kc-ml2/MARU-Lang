import unittest
from unittest.mock import AsyncMock, patch
from maru_lang.services.audit import summary, audit_tool, record


class AuditTests(unittest.IsolatedAsyncioTestCase):
    def test_summary_excludes_secrets_and_bounds_results(self):
        result = {'results': [{'path': 'a.md', 'matches': [{'text': 'SECRET'}],
                              'download': {'status': 'ready', 'url': 'SECRET'},
                              'token': 'SECRET'}] * 100, 'truncated': True}
        out = summary(result)
        self.assertNotIn('SECRET', str(out))
        self.assertEqual(out['result_count'], 100)
        self.assertEqual(len(out['results']), 50)
        self.assertTrue(out['log_truncated'])

    async def test_tool_success_and_error(self):
        @audit_tool
        async def example(fail=False):
            if fail:
                raise ValueError('sensitive detail')
            return {'results': [], 'truncated': False}
        with patch('maru_lang.services.audit.record', new_callable=AsyncMock) as save:
            await example()
            self.assertEqual(save.call_args.args, ('tool_completed',))
            with self.assertRaises(ValueError):
                await example(True)
            self.assertEqual(save.call_args.kwargs['error_code'], 'ValueError')
            self.assertNotIn('sensitive detail', str(save.call_args))

    async def test_write_failure_is_nonfatal(self):
        with patch('maru_lang.services.audit.McpAuditEvent.create', new_callable=AsyncMock,
                   side_effect=RuntimeError('secret')):
            await record('tool_completed')
