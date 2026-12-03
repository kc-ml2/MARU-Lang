# Document extraction pilot

The initial operator command supports PDF, DOCX, XLS, XLSX, HWP (3/5), HWPX and HWPML, with kordoc 4.14.0.
Markdown/text sources are searched directly and are not cached. Extraction runs
locally with KORDOC_OFFLINE=1, OCR/formula OCR disabled, and header/footer removal
disabled. No LLM API or OCR model download is requested. This is an application
network policy, not an OS network sandbox.

Install into a dedicated directory (installation needs network access):

```sh
npm install --prefix /absolute/parser-dir --ignore-scripts --omit=optional \
  --no-audit --no-fund kordoc@4.14.0 pdfjs-dist@4.10.38
```

Requires Node >=18 (tested with Node 22) and Linux prlimit/taskset. No Docker image
changes are included yet. Preserve the generated package-lock.json for deployment.

```sh
maru admin extract-file --storage-id STORAGE_ID --path 'documents/report.pdf' \
  --kordoc-package /absolute/parser-dir/node_modules/kordoc
```

The command is local operator-only, not an MCP tool. It prints status and cache
key, never extracted content. No original files are modified. Sources are copied
with no-follow directory-descriptor traversal, limited to 32 MiB. The parser reads
that copy, whose SHA-256 is recorded. Output is limited to 8 MiB and each parser
invocation has a 600-second wall-clock timeout. taskset restricts the process and
inherited worker affinity to the first two available logical CPUs (not necessarily
two physical cores). There is no cumulative CPU-time limit. Timeout kills the
isolated process group and waits for termination. V8 heap remains limited to
512 MiB (not a total process-memory limit). A PDF requiring both parsing and OCR
can use two invocations; the batch service still has its separate two-hour limit.

Cache layout: `<cache-root>/<storage-id>/<cache-key>/{content.md,manifest.json}`.
The key incorporates source hash, parser version, adapter hash and options.
Manifest retains parser warnings and page projections without inventing page
numbers for formats such as DOCX. `ready` means nonempty extraction, not guaranteed
complete reproduction of the source. Empty output is `no_text`.

Publication uses a private temporary directory and atomic rename; source copies
are removed before publication. Cache must not overlap any shared storage or be
registered as one. Files have private permissions. Do not expose caches through
browse or download. Cache files may contain sensitive document text.

Caches now live at filesystem.root/cache/extracted, with private source pointers
keyed by storage ID, resolved source root and relative path. No DB mapping is needed
for this pilot. find_storage searches ready PDF/DOCX/XLS/XLSX/HWP/HWPX/HWPML caches and returns original
paths; location_source=extracted_text marks cache line numbers (not PDF pages).
include_content=true returns complete extracted Markdown under the existing limits.
Cached content hashes are always verified. Source freshness uses the size and
mtime recorded at extraction, so lookups avoid re-reading every source; legacy
pointers are verified by SHA-256 once and then upgraded. A same-size rewrite that
also restores the original mtime is not detected. Stale/missing caches are
excluded and reported in extraction_statuses. Eligible candidates
are enumerated without a fixed count cap. Search uses 128-path batches with a
20-second admission budget; each ripgrep process retains its own timeout. Partial
searches return a per-storage path cursor; validated cache paths are searched per batch. Identical
caches map back to all eligible original paths. Individual
reads/subprocesses may extend past that deadline. No automatic extraction or cleanup.
The cache is operator-controlled, not a shared storage. The pilot does not fully
sandbox parser memory/network or guarantee a filesystem snapshot during searches.

## Supported input policy

The shared policy lives in services/document_formats.py. Parser inputs are .pdf,
.docx, .xls, .xlsx, .hwp (HWP3/HWP5), .hwpx and .hwpml, case-insensitively.
PNG/JPG/JPEG/WebP are recognized but reported as needs_ocr without invoking the
parser, because kordoc implicitly OCRs images and the OCR pilot is not validated.
PPTX, legacy DOC, GIF and arbitrary XML are not enabled. New extensions do not
trigger bulk extraction; operators still prepare individual caches explicitly.
Real sample validation covers PDF, DOCX and one XLSX; other parser formats are
eligible but not yet verified against local production samples.

## Batch refresh

Set extraction.kordoc_package in YAML. Use `maru admin extract-storage --all
--dry-run` to inspect candidates, then `maru admin extract-storage --all --ocr`
to process sequentially. Replace --all with --storage-id ID for one storage.
OCR applies only to PDFs that need it; standalone images still report needs_ocr.
One file failure does not abort other files. A nonblocking cache-root flock prevents
overlapping batches. Batch extraction enumerates candidates up to a 100,000-file
cap; reaching it sets truncated and logs extraction_candidate_budget_reached
instead of failing silently. Enumeration timeouts fail that storage explicitly.
Cache publication is atomic and visible to subsequent requests without server restart.

Current host runs maru-extract.timer every six hours (00/06/12/18 UTC plus up to
five minutes jitter; 09/15/21/03 KST), with missed-run catch-up. The oneshot service
has a two-hour wall limit and 2 GiB memory cgroup limit. Inspect with:

```sh
systemctl --user list-timers maru-extract.timer
journalctl --user -u maru-extract.service -f
systemctl --user start maru-extract.service
systemctl --user disable --now maru-extract.timer
```

Disabling the timer does not stop an active job; use `systemctl --user stop
maru-extract.service` if needed. File failures are reported in summaries even when
the batch exits successfully. No automatic cache garbage collection is performed.
