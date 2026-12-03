"""Download capabilities: issuance, authorization reuse and version binding."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from maru_lang.services.download import create_download_url, resolve_download
from maru_lang.utils.security import TokenCodec


def _context(root: Path) -> SimpleNamespace:
    return SimpleNamespace(
        settings=SimpleNamespace(
            filesystem_root=root,
            public_url='https://maru.example',
            download_url_expire_seconds=300,
        ),
        tokens=TokenCodec('s' * 32),
    )


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_batch_root_skips_repeated_authorization(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a.txt').write_text('content')
            context = _context(root)
            with patch('maru_lang.services.download.authorized_storage_root',
                       new=AsyncMock(side_effect=AssertionError('must not re-authorize'))):
                issued = await create_download_url(
                    context, requester=SimpleNamespace(id=1), team_id=1,
                    storage_id='storage', path='a.txt', root=root)
            self.assertEqual(issued['path'], 'a.txt')
            self.assertTrue(issued['url'].startswith('https://maru.example/files/download?token='))
            self.assertEqual(issued['size'], 7)

    async def test_resolve_rechecks_access_and_file_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'a.txt'
            target.write_text('content')
            context = _context(root)
            issued = await create_download_url(
                context, requester=SimpleNamespace(id=1), team_id=1,
                storage_id='storage', path='a.txt', root=root)
            token = issued['url'].split('token=', 1)[1]
            user = SimpleNamespace(id=1)
            with patch('maru_lang.services.download.User.get_or_none',
                       new=AsyncMock(return_value=user)), \
                 patch('maru_lang.services.download.authorized_storage_root',
                       new=AsyncMock(return_value=root)) as authorize:
                self.assertEqual(await resolve_download(context, token), target)
                authorize.assert_awaited_once()
                target.write_text('changed')
                with self.assertRaises(FileNotFoundError):
                    await resolve_download(context, token)

    async def test_resolve_rejects_tokens_for_other_purposes(self):
        context = _context(Path('/tmp'))
        token, _ = context.tokens.create({'typ': 'other', 'sub': '1'}, __import__('datetime').timedelta(seconds=60))
        with self.assertRaises(PermissionError):
            await resolve_download(context, token)
        with self.assertRaises(PermissionError):
            await resolve_download(context, 'not-a-token')


if __name__ == '__main__':
    unittest.main()
