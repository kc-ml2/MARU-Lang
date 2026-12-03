"""Contract tests for the required ripgrep filesystem search engine."""
import os
import shutil
import tempfile
import unittest
import unicodedata
from pathlib import Path
from unittest.mock import patch

from maru_lang.services.search import RipgrepSearch, target_chunks


@unittest.skipUnless(shutil.which("rg"), "ripgrep is required for search tests")
class RipgrepSearchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "docs").mkdir()
        (self.root / ".hidden").mkdir()
        (self.root / "docs" / "alpha.md").write_text(
            "first line\n한글 needle here\nNEEDLE again\n", encoding="utf-8"
        )
        (self.root / "docs" / "beta.txt").write_text(
            "needle elsewhere\n", encoding="utf-8"
        )
        (self.root / ".hidden" / "note.md").write_text(
            "hidden needle\n", encoding="utf-8"
        )
        (self.root / ".ignore").write_text("docs/beta.txt\n", encoding="utf-8")
        outside = self.root.parent / f"{self.root.name}-outside.txt"
        outside.write_text("needle outside\n", encoding="utf-8")
        self.outside = outside
        (self.root / "outside-link").symlink_to(outside)
        self.search = RipgrepSearch(shutil.which("rg"))

    def tearDown(self):
        self.directory.cleanup()
        self.outside.unlink(missing_ok=True)

    def test_find_files_is_sorted_hidden_and_does_not_follow_symlinks(self):
        result = self.search.find_files(self.root, include_globs=("*.md",))
        self.assertEqual(
            [item["path"] for item in result.results],
            [".hidden/note.md", "docs/alpha.md"],
        )
        self.assertEqual(result.backend, "ripgrep")
        self.assertFalse(result.truncated)

    def test_literal_search_returns_utf8_byte_column_and_ignores_ignore_files(self):
        result = self.search.search_text(
            self.root, "needle", include_globs=("docs/**",)
        )
        self.assertEqual(
            [(item["path"], item["line"], item["byte_column"]) for item in result.results],
            [("docs/alpha.md", 2, 8), ("docs/beta.txt", 1, 1)],
        )

    def test_regex_case_insensitive_search_and_truncation(self):
        result = self.search.search_text(
            self.root, "needle", mode="regex", case_sensitive=False, max_results=2
        )
        self.assertEqual(len(result.results), 2)
        self.assertTrue(result.truncated)

    def test_subdirectory_results_remain_storage_relative(self):
        result = self.search.find_files(self.root, path="docs", name_glob="*.txt")
        self.assertEqual(result.results, ({"path": "docs/beta.txt", "type": "file"},))

    def test_newline_filename_is_one_path(self):
        (self.root / 'line\nbreak.txt').write_text('needle')
        result = self.search.find_files(self.root, name_glob='line*')
        self.assertEqual(result.results, ({'path': 'line\nbreak.txt', 'type': 'file'},))

    def test_non_utf8_content_does_not_fail_search(self):
        (self.root / 'invalid.txt').write_bytes(b'needle \xff\n')
        result = self.search.search_text(self.root, 'needle', include_globs=('invalid.txt',))
        self.assertEqual(result.results[0]['text'], 'needle \ufffd')

    def test_non_utf8_filename_is_skipped_without_lossy_path(self):
        path = os.fsencode(self.root) + b'/invalid-\xff.txt'
        try:
            file = open(path, 'wb')
        except OSError as exc:
            self.skipTest(f'Filesystem does not support non-UTF-8 filenames: {exc}')
        with file:
            file.write(b'needle')
        files = self.search.find_files(self.root)
        matches = self.search.search_text(self.root, 'needle')
        self.assertFalse(any('invalid-' in item['path'] for item in files.results))
        self.assertFalse(any('invalid-' in item['path'] for item in matches.results))

    def test_output_budget_marks_partial_results(self):
        (self.root / 'large.txt').write_text('needle ' * 10000)
        search = RipgrepSearch(max_output_bytes=1024)
        result = search.search_text(self.root, 'needle', include_globs=('large.txt',))
        self.assertTrue(result.truncated)

    def test_exact_result_limit_is_not_truncated(self):
        result = self.search.find_files(self.root, name_glob='alpha.md', max_results=1)
        self.assertFalse(result.truncated)

    def test_name_glob_normalizes_unicode_but_preserves_real_paths(self):
        for filename in ("보고서.txt", unicodedata.normalize("NFD", "보고서.txt")):
            (self.root / "docs" / filename).write_text("report")
        expected = sorted(p.relative_to(self.root).as_posix()
                          for p in (self.root / "docs").glob("*.txt")
                          if p.name != "beta.txt")
        for pattern in ("*보고서*", unicodedata.normalize("NFD", "*보고서*")):
            for case_sensitive in (True, False):
                with self.subTest(pattern=pattern, case_sensitive=case_sensitive):
                    result = self.search.find_files(
                        self.root, path="docs", name_glob=pattern,
                        case_sensitive=case_sensitive,
                    )
                    self.assertEqual([r["path"] for r in result.results], expected)
                    for item in result.results:
                        self.assertEqual((self.root / item["path"]).read_text(), "report")

    def test_name_glob_ignores_case_by_default_with_opt_in_sensitive_mode(self):
        (self.root / "Report.TXT").write_text("report")
        result = self.search.find_files(self.root, name_glob="*report*")
        self.assertEqual(result.results, ({"path": "Report.TXT", "type": "file"},))
        self.assertFalse(self.search.find_files(
            self.root, name_glob="*report*", case_sensitive=True,
        ).results)
        self.assertTrue(self.search.find_files(
            self.root, name_glob="Report.*", case_sensitive=True,
        ).results)
        # Path filters retain ripgrep semantics even with insensitive name matching.
        self.assertFalse(self.search.find_files(
            self.root, name_glob="*report*", include_globs=("*.txt",),
        ).results)
        self.assertFalse(self.search.find_files(
            self.root, name_glob="*report*", exclude_globs=("*.TXT",),
        ).results)

    def test_name_glob_is_basename_only_and_requires_explicit_wildcards(self):
        (self.root / "docs" / "Report.txt").write_text("report")
        for pattern in ("report", "*docs*"):
            self.assertFalse(self.search.find_files(self.root, name_glob=pattern).results)

    def test_target_chunks_bound_one_command_line(self):
        targets = [f"docs/{i:05}-{'x' * 30}.md" for i in range(200)]
        chunks = list(target_chunks(targets, budget=512))
        self.assertGreater(len(chunks), 1)
        self.assertEqual([t for chunk in chunks for t in chunk], targets)
        for chunk in chunks:
            self.assertLessEqual(len(" ".join(chunk).encode()), 512 + 64)

    def test_text_search_keeps_all_candidate_targets(self):
        for i in range(60):
            (self.root / "docs" / f"f{i:03}.md").write_text(f"needle {i}\n")
        candidates = [f"docs/f{i:03}.md" for i in range(60)]
        result = self.search.search_text(
            self.root, "needle", text_only=True, candidate_paths=candidates,
            max_files=100, matches_per_file=1)
        self.assertEqual(len({m["path"] for m in result.results}), 60)
        self.assertFalse(result.truncated)

        # Force several bounded ripgrep invocations and confirm they aggregate.
        with patch("maru_lang.services.search.target_chunks",
                   side_effect=lambda targets: target_chunks(targets, budget=256)):
            split = self.search.search_text(
                self.root, "needle", text_only=True, candidate_paths=candidates,
                max_files=100, matches_per_file=1)
        self.assertEqual([m["path"] for m in split.results],
                         [m["path"] for m in result.results])
        self.assertFalse(split.truncated)

    def test_missing_executable_fails_fast(self):
        with patch("maru_lang.services.search.shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "ripgrep is required"):
                RipgrepSearch()


if __name__ == "__main__":
    unittest.main()
