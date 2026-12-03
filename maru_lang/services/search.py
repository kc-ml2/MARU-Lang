"""Deterministic filesystem search powered exclusively by ripgrep."""
from __future__ import annotations

import base64
import fnmatch
import json
import shutil
import subprocess
import unicodedata
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Literal, Sequence

from maru_lang.services.filesystem import resolve_within
from maru_lang.services.search_process import OutputLimitReached, records

SearchMode = Literal["literal", "regex"]

# Keep each ripgrep invocation well below the platform argv limit when a
# text-only search passes thousands of candidate paths as explicit targets.
ARGV_TARGET_BUDGET = 64 * 1024


def target_chunks(targets: Sequence[str], budget: int = ARGV_TARGET_BUDGET):
    """Split explicit targets so one command line stays bounded."""
    chunk: list[str] = []
    size = 0
    for target in targets:
        length = len(target.encode("utf-8")) + 1
        if chunk and size + length > budget:
            yield chunk
            chunk, size = [], 0
        chunk.append(target)
        size += length
    if chunk:
        yield chunk


@dataclass(frozen=True, slots=True)
class TextMatch:
    path: str
    line: int
    byte_column: int
    text: str


@dataclass(frozen=True, slots=True)
class SearchResult:
    backend: Literal["ripgrep"]
    results: tuple[dict[str, object], ...]
    truncated: bool


class RipgrepSearch:
    """The required, process-wide filesystem search engine."""

    name = "ripgrep"

    def __init__(self, executable: str | None = None, timeout_seconds: float = 10.0,
                 max_output_bytes: int = 8 * 1024 * 1024):
        resolved = executable or shutil.which("rg")
        if resolved is None:
            raise RuntimeError(
                "ripgrep is required but rg was not found; install ripgrep or set "
                "MARU_RIPGREP_PATH"
            )
        self.executable = resolved
        if timeout_seconds <= 0 or max_output_bytes <= 0:
            raise ValueError("Search timeout and output budget must be positive")
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes
        completed = self._run(Path.cwd(), ["--version"])
        if completed.returncode != 0:
            raise RuntimeError("failed to execute ripgrep")
        self.version = completed.stdout.splitlines()[0].strip()

    def _run(
        self, root: Path, arguments: Sequence[str]
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                [self.executable, *arguments],
                cwd=root,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"ripgrep executable was not found: {self.executable!r}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("ripgrep search timed out") from exc

    @staticmethod
    def _validate_limit(max_results: int) -> None:
        if not 1 <= max_results <= 10_000:
            raise ValueError("max_results must be between 1 and 10000")

    @staticmethod
    def _roots(root: Path, path: str) -> tuple[Path, Path]:
        storage_root = root.resolve(strict=True)
        search_root = resolve_within(storage_root, path)
        if not search_root.is_dir():
            raise ValueError("path is not a directory")
        return storage_root, search_root

    def iter_files(self, root: Path, *, path: str = ".", include_globs=(), exclude_globs=()):
        """Stream rg paths; no file-count or cumulative byte cap on enumeration.

        Memory stays record-bounded; the subprocess still has a wall deadline.
        Callers must close the generator when stopping early.
        """
        storage_root, search_root = self._roots(root, path)
        arguments = ['--no-config', '--files', '--null', '--sort', 'path', '--hidden', '--no-ignore']
        for glob in include_globs:
            arguments.extend(('--glob', glob))
        for glob in exclude_globs:
            arguments.extend(('--glob', '!' + glob))
        arguments.append('.')
        prefix = search_root.relative_to(storage_root)
        with closing(records(self.executable, search_root, arguments, separator=b'\0',
                             timeout=self.timeout_seconds, max_output_bytes=2**63 - 1)) as output:
            for raw in output:
                try:
                    relative = raw.decode('utf-8').removeprefix('./')
                except UnicodeDecodeError:
                    continue
                yield (PurePosixPath(prefix.as_posix()) / relative).as_posix()

    def find_files(
        self,
        root: Path,
        *,
        path: str = ".",
        name_glob: str | None = None,
        case_sensitive: bool = False,
        include_globs: Sequence[str] = (),
        exclude_globs: Sequence[str] = (),
        max_results: int = 200,
    ) -> SearchResult:
        self._validate_limit(max_results)
        storage_root, search_root = self._roots(root, path)
        arguments = [
            "--no-config", "--files", "--null", "--sort", "path", "--hidden", "--no-ignore",
        ]
        for glob in include_globs:
            arguments.extend(("--glob", glob))
        for glob in exclude_globs:
            arguments.extend(("--glob", f"!{glob}"))
        arguments.append(".")
        # Normalize only comparison strings, never paths returned to callers.
        normalized_glob = (
            unicodedata.normalize("NFC", name_glob) if name_glob is not None else None
        )
        if normalized_glob is not None and not case_sensitive:
            normalized_glob = normalized_glob.casefold()
        prefix = search_root.relative_to(storage_root)
        found: list[dict[str, object]] = []
        truncated = False
        try:
            with closing(self._records(search_root, arguments, b"\0")) as output:
                for raw_path in output:
                    try:
                        decoded = raw_path.decode("utf-8")
                    except UnicodeDecodeError:
                        # Never return a lossy path that might name a different file.
                        continue
                    relative = PurePosixPath(decoded.removeprefix("./"))
                    if normalized_glob is not None:
                        name = unicodedata.normalize("NFC", relative.name)
                        if not case_sensitive:
                            name = name.casefold()
                        if not fnmatch.fnmatchcase(name, normalized_glob):
                            continue
                    if len(found) == max_results:
                        truncated = True
                        break
                    full_path = (PurePosixPath(prefix.as_posix()) / relative).as_posix()
                    found.append({"path": full_path, "type": "file"})
        except OutputLimitReached:
            truncated = True
        return SearchResult(self.name, tuple(found), truncated)

    def search_text(
        self,
        root: Path,
        pattern: str,
        *,
        path: str = ".",
        mode: SearchMode = "literal",
        text_only: bool = False,
        candidate_paths: Sequence[str] | None = None,
        max_files: int | None = None,
        matches_per_file: int = 3,
        case_sensitive: bool = True,
        include_globs: Sequence[str] = (),
        exclude_globs: Sequence[str] = (),
        max_results: int = 200,
    ) -> SearchResult:
        self._validate_limit(max_results)
        if max_files is not None:
            self._validate_limit(max_files)
        self._validate_limit(matches_per_file)
        if not pattern:
            raise ValueError("pattern must not be empty")
        if mode not in ("literal", "regex"):
            raise ValueError("mode must be 'literal' or 'regex'")
        storage_root, search_root = self._roots(root, path)
        arguments = [
            "--no-config", "--json", "--sort", "path", "--hidden", "--no-ignore",
        ]
        if mode == "literal":
            arguments.append("--fixed-strings")
        if not case_sensitive:
            arguments.append("--ignore-case")
        targets = ["."]
        if text_only:
            # rg positive --glob overrides --type; enumerate the intersection first.
            from maru_lang.services.unified_search import TEXT_GLOBS
            if candidate_paths is None:
                candidates = self.find_files(root, path=path, include_globs=include_globs,
                                             exclude_globs=exclude_globs, max_results=10000)
                if candidates.truncated:
                    raise ValueError("Text candidate budget exceeded; narrow path or filters")
                candidate_paths = [item["path"] for item in candidates.results]
            targets = ["./" + str(Path(p).relative_to(search_root.relative_to(storage_root)))
                       for p in candidate_paths
                       if any(fnmatch.fnmatchcase(Path(p).name.casefold(), g) for g in TEXT_GLOBS)]
            if not targets:
                return SearchResult(self.name, (), False)
        else:
            for glob in include_globs:
                arguments.extend(("--glob", glob))
            for glob in exclude_globs:
                arguments.extend(("--glob", f"!{glob}"))
        prefix = search_root.relative_to(storage_root)
        matches: list[TextMatch] = []
        file_counts: dict[str, int] = {}
        omitted_paths: set[str] = set()
        result_bytes = 0
        truncated = False
        for chunk in target_chunks(targets):
            try:
                with closing(self._records(search_root, [*arguments, "--", pattern, *chunk],
                                           b"\n")) as output:
                    for output_line in output:
                        event = json.loads(output_line)
                        if event.get("type") != "match":
                            continue
                        data = event["data"]
                        try:
                            path_text = self._json_text(data["path"], errors="strict")
                        except UnicodeDecodeError:
                            continue
                        relative = PurePosixPath(path_text.removeprefix("./"))
                        full_path = (PurePosixPath(prefix.as_posix()) / relative).as_posix()
                        if max_files is not None and full_path not in file_counts:
                            if len(file_counts) == max_files:
                                truncated = True
                                break
                            file_counts[full_path] = 0
                        text = self._json_text(data["lines"], errors="replace").rstrip("\r\n")
                        for submatch in data["submatches"]:
                            if max_files is not None and file_counts[full_path] >= matches_per_file:
                                omitted_paths.add(full_path)
                                break
                            match_bytes = len(full_path.encode("utf-8")) + len(text.encode("utf-8")) + 128
                            if (max_files is None and len(matches) == max_results) or result_bytes + match_bytes > self.max_output_bytes:
                                truncated = True
                                break
                            result_bytes += match_bytes
                            if max_files is not None:
                                file_counts[full_path] += 1
                            matches.append(TextMatch(
                                full_path, data["line_number"], submatch["start"] + 1, text,
                            ))
                        if truncated:
                            break
            except OutputLimitReached:
                truncated = True
            if truncated:
                break
        return SearchResult(
            self.name, tuple({**asdict(match), **(
                {"matches_truncated": True} if match.path in omitted_paths else {}
            )} for match in matches), truncated
        )

    def _records(self, root: Path, arguments: Sequence[str], separator: bytes):
        return records(
            self.executable, root, arguments, separator=separator,
            timeout=self.timeout_seconds, max_output_bytes=self.max_output_bytes,
        )

    @staticmethod
    def _json_text(value: dict, *, errors: str) -> str:
        if "text" in value:
            return value["text"]
        return base64.b64decode(value["bytes"], validate=True).decode("utf-8", errors=errors)
