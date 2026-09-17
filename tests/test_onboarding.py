import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import httpx
from maru_lang.app import create_app
from maru_lang.services.connection_mail import connection_email, connection_email_html


class OnboardingTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_document_without_database_or_auth(self):
        settings = SimpleNamespace(public_url='https://maru.example', secret_key='x' * 32,
                                   ripgrep_path=None)
        with patch('maru_lang.app.create_email_service', return_value=None), patch(
                'maru_lang.app.RipgrepSearch', return_value=MagicMock()):
            app = create_app(settings)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://maru.example') as client:
            response = await client.get('/onboarding.md')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers['content-type'].startswith('text/markdown'))
        self.assertIn('https://maru.example/mcp', response.text)
        self.assertIn('browse_storage', response.text)
        self.assertIn('find_storage', response.text)
        self.assertNotIn('x' * 32, response.text)
        self.assertIn('<YOUR_API_TOKEN>', response.text)
        self.assertNotIn('Never read, print, or validate', response.text)
        self.assertIn('ask your agent to help configure', response.text)

    async def test_html_escaping_and_multipart_delivery(self):
        from email import message_from_string
        from maru_lang.adapters.smtp_email import SMTPEmailService
        html = connection_email_html('<secret&>', 'https://maru.example/mcp', '<expiry>')
        self.assertNotIn('<secret&>', html)
        self.assertIn('&lt;secret&amp;&gt;', html)
        self.assertIn('Copy this into your agent', html)
        service = SMTPEmailService(host='smtp.example', port=587, username='sender@example.com', password='dummy')
        with patch('maru_lang.adapters.smtp_email.smtplib.SMTP') as smtp:
            self.assertTrue(await service.send_api_token('user@example.com', 'dummy-token', 'https://maru.example/mcp', 'later'))
        raw = smtp.return_value.__enter__.return_value.sendmail.call_args.args[2]
        message = message_from_string(raw)
        self.assertEqual(message.get_content_type(), 'multipart/alternative')
        self.assertEqual([part.get_content_type() for part in message.get_payload()], ['text/plain', 'text/html'])

    async def test_email_copyable_prompt_has_no_token(self):
        subject, body = connection_email('test-secret-value', 'https://maru.example/mcp', '2030-01-01T00:00:00Z')
        self.assertIn('Connect to MARU', subject)
        self.assertIn('https://maru.example/onboarding.md', body)
        self.assertEqual(body.count('test-secret-value'), 1)
        self.assertNotIn('test-secret-value', body.split('YOUR API TOKEN')[0])
        self.assertIn('2030-01-01T00:00:00Z', body)
        self.assertIn('Use this token for Bearer authentication.', body)
        self.assertNotIn('Do not copy this entire email', body)
        self.assertTrue(subject.isascii() or '—' in subject)
        self.assertFalse(any('\uac00' <= c <= '\ud7a3' for c in body))
