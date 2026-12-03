"""Bounded tree listing and path containment guarantees."""
import tempfile
import unittest
from pathlib import Path

from maru_lang.services.filesystem import list_tree, resolve_within, stat_path


class FilesystemTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / 'docs').mkdir()
        (self.root / 'docs' / 'a.md').write_text('a')
        (self.root / 'docs' / 'nested').mkdir()
        (self.root / 'docs' / 'nested' / 'b.md').write_text('bb')
        (self.root / 'top.txt').write_text('top')

    def tearDown(self):
        self.directory.cleanup()

    def test_listing_is_sorted_and_depth_limited(self):
        shallow = list_tree(self.root, max_depth=0)
        self.assertEqual([e['path'] for e in shallow.results],
                         ['docs', 'top.txt'])
        deep = list_tree(self.root, max_depth=5)
        self.assertEqual([e['path'] for e in deep.results],
                         ['docs', 'docs/a.md', 'docs/nested', 'docs/nested/b.md', 'top.txt'])
        self.assertFalse(deep.truncated)

    def test_listing_reports_truncation(self):
        result = list_tree(self.root, max_results=2)
        self.assertEqual(len(result.results), 2)
        self.assertTrue(result.truncated)

    def test_listing_never_follows_symlinks(self):
        outside = self.root.parent / f'{self.root.name}-outside'
        outside.mkdir()
        (outside / 'secret.txt').write_text('secret')
        try:
            (self.root / 'link').symlink_to(outside)
            result = list_tree(self.root, max_depth=5)
            entry = next(e for e in result.results if e['path'] == 'link')
            self.assertEqual(entry['type'], 'symlink')
            self.assertIsNone(entry['size'])
            self.assertFalse(any(e['path'].startswith('link/') for e in result.results))
        finally:
            (self.root / 'link').unlink(missing_ok=True)
            (outside / 'secret.txt').unlink()
            outside.rmdir()

    def test_traversal_and_escapes_are_rejected(self):
        outside = self.root.parent / f'{self.root.name}-escape.txt'
        outside.write_text('escape')
        try:
            (self.root / 'escape').symlink_to(outside)
            for path in ('../', '/etc', 'docs/../../'):
                with self.assertRaises((ValueError, OSError)):
                    resolve_within(self.root, path)
            with self.assertRaises(ValueError):
                resolve_within(self.root, 'escape')
            with self.assertRaises(ValueError):
                list_tree(self.root, path='escape')
        finally:
            (self.root / 'escape').unlink(missing_ok=True)
            outside.unlink(missing_ok=True)

    def test_stat_reports_symlink_without_following(self):
        outside = self.root.parent / f'{self.root.name}-stat.txt'
        outside.write_text('x')
        try:
            (self.root / 'link').symlink_to(outside)
            self.assertEqual(stat_path(self.root, path='link')['type'], 'symlink')
            info = stat_path(self.root, path='docs/a.md')
            self.assertEqual((info['type'], info['size']), ('file', 1))
            self.assertEqual(stat_path(self.root, path='docs')['type'], 'directory')
        finally:
            (self.root / 'link').unlink(missing_ok=True)
            outside.unlink(missing_ok=True)


if __name__ == '__main__':
    unittest.main()
