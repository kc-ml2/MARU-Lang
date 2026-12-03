"""Operator-driven, immutable extraction caches. Not yet a search backend."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import signal
import tempfile
from maru_lang.services.document_formats import is_extractable, IMAGE_EXTENSIONS

MAX_SOURCE = 32 * 1024 * 1024
MAX_OUTPUT = 8 * 1024 * 1024
PARSER_TIMEOUT_SECONDS = 600


def run_parser(command, *, cwd, env, timeout=PARSER_TIMEOUT_SECONDS):
    """Bound wall time and kill the entire isolated process group on timeout."""
    cpus = sorted(os.sched_getaffinity(0))[:2]
    if not cpus:
        raise RuntimeError('No available CPUs for extraction')
    command = ['taskset', '--cpu-list', ','.join(map(str, cpus)), *command]
    with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=True) as process:
        try:
            return process.wait(timeout=timeout)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise


def _open_source(root: Path, path: str):
    """Open a storage-relative regular file without following symlinks."""
    relative = PurePosixPath(path)
    if relative.is_absolute() or '..' in relative.parts or not relative.parts:
        raise ValueError('Expected a storage-relative file path')
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    finally:
        os.close(fd)
    return os.fdopen(file_fd, 'rb')


def source_stat(root: Path, path: str) -> os.stat_result:
    """Stat a source file safely; cheap enough to run on every cache lookup."""
    with _open_source(root, path) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Source must be a regular file')
        return info


def source_bytes(root: Path, path: str) -> tuple[bytes, os.stat_result]:
    """Read a source file once and return its validated stat identity."""
    with _open_source(root, path) as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_SOURCE:
            raise ValueError('Source must be a regular file of at most 32 MiB')
        raw = stream.read(MAX_SOURCE + 1)
        after = os.fstat(stream.fileno())
        if len(raw) > MAX_SOURCE or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('Source changed during read')
        return raw, before


def extract(root: Path, storage_id: str, path: str, cache_root: Path, package_root: Path,
            ocr: bool = False):
    if not is_extractable(path):
        raise ValueError('Unsupported kordoc document extension; text files need no cache')
    if Path(path).suffix.lower() in IMAGE_EXTENSIONS:
        # kordoc automatically invokes OCR for images, even with ocr:false.
        # Keep this blocked until the OCR runtime has passed validation.
        source_bytes(root, path)
        return {'status': 'needs_ocr', 'error_code': 'image_ocr_not_validated'}
    if PurePosixPath(storage_id).name != storage_id or storage_id in ('.', '..'):
        raise ValueError('Invalid storage ID')
    if not cache_root.is_absolute():
        raise ValueError('Cache root must be absolute')
    root = root.resolve(strict=True)
    cache_root = cache_root.resolve()
    if cache_root == root or root in cache_root.parents or cache_root in root.parents:
        raise ValueError('Cache and source roots must not overlap')
    package = json.loads((package_root / 'package.json').read_text())
    if package.get('name') != 'kordoc' or package.get('version') != '4.14.0':
        raise ValueError('Expected kordoc 4.14.0')
    if ocr:
        if Path(path).suffix.lower() != '.pdf':
            raise ValueError('OCR currently supports PDF only')
        plain = extract(root, storage_id, path, cache_root, package_root)
        if plain['status'] != 'needs_ocr':
            return plain
    model_root = cache_root.parent / 'models'
    model_hashes = {}
    if ocr:
        for model in sorted(model_root.rglob('*')):
            if model.is_file() and not model.name.endswith('.tmp'):
                model_hashes[model.relative_to(model_root).as_posix()] = hashlib.sha256(model.read_bytes()).hexdigest()
        if not model_hashes:
            raise ValueError('Prepare OCR models before offline extraction')
    raw, source = source_bytes(root, path)
    source_hash = hashlib.sha256(raw).hexdigest()
    adapter = Path(__file__).with_name('extract_kordoc.mjs')
    runtime_versions = {}
    for dependency in ('@hyzyla/pdfium', 'onnxruntime-node', 'sharp', 'pdfjs-dist'):
        metadata_path = package_root.parent / dependency / 'package.json'
        if metadata_path.exists():
            runtime_versions[dependency] = json.loads(metadata_path.read_text())['version']
    specification = {'runtime_versions': runtime_versions, 'source_sha256': source_hash, 'parser': 'kordoc', 'version': '4.14.0',
                     'adapter_sha256': hashlib.sha256(adapter.read_bytes()).hexdigest(),
                     'options': {'ocr': ocr, 'formulaOcr': False, 'removeHeaderFooter': False},
                     'ocr_model_hashes': model_hashes,
                     'schema_version': 2}
    key = hashlib.sha256(json.dumps(specification, sort_keys=True).encode()).hexdigest()
    storage_cache = cache_root / storage_id
    storage_cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    final = storage_cache / key
    if final.exists():
        manifest = json.loads((final / 'manifest.json').read_text())
        if 'OCR_FAILED' not in manifest.get('warnings', []):
            return {'cache_key': key, 'status': manifest['status'], 'reused': True,
                    'source_size': source.st_size,
                    'source_modified_at_ns': source.st_mtime_ns}
        # Failed OCR must not poison the immutable successful cache namespace.
        import shutil
        shutil.rmtree(final)
    with tempfile.TemporaryDirectory(prefix='.extract-', dir=storage_cache) as temp:
        temp = Path(temp)
        source = temp / ('source' + Path(path).suffix.lower())
        source.write_bytes(raw)
        source.chmod(0o600)
        output = temp / 'result.json'
        # prlimit avoids preexec_fn in a threaded server. No parser stderr/body in logs.
        command = ['prlimit', f'--fsize={MAX_OUTPUT}', '--nofile=128', '--',
                   'node', '--max-old-space-size=512', str(adapter),
                   str(package_root / 'dist/index.js'), str(source), str(output), str(ocr).lower()]
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(temp),
               'KORDOC_OFFLINE': '1', 'TMPDIR': str(temp),
               'KORDOC_MODEL_CACHE': str(model_root), 'OMP_NUM_THREADS': '2'}
        try:
            returncode = run_parser(command, cwd=temp, env=env)
        except subprocess.TimeoutExpired:
            return {'status': 'failed', 'error_code': 'timeout'}
        if returncode != 0 or not output.exists():
            return {'status': 'failed', 'error_code': 'parser_failed', 'returncode': returncode}
        if output.stat().st_size > MAX_OUTPUT:
            return {'status': 'failed', 'error_code': 'output_too_large'}
        data = json.loads(output.read_text())
        if 'OCR_FAILED' in data.get('warnings', []):
            return {'status': 'failed', 'error_code': 'ocr_failed'}
        text = data.get('markdown')
        if not isinstance(text, str):
            raise ValueError('Parser returned invalid text')
        # Retain parser-provided page projection, without inventing DOCX page numbers.
        pages = data.get('pages', [])
        content = temp / 'content.md'
        content.write_text(text, encoding='utf-8'); content.chmod(0o600)
        manifest = {**specification, 'status': ('needs_ocr' if 'NEEDS_OCR' in data.get('warnings', []) else
                               'ready' if text.strip() else 'no_text'),
                    'content_sha256': hashlib.sha256(content.read_bytes()).hexdigest(),
                    'warnings': data.get('warnings', []), 'pages': pages}
        (temp / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False))
        (temp / 'manifest.json').chmod(0o600)
        source.unlink(); output.unlink()
        try:
            os.rename(temp, final)
        except FileExistsError:
            pass
    return {'cache_key': key, 'status': manifest['status'], 'reused': False,
            'source_size': source.st_size,
            'source_modified_at_ns': source.st_mtime_ns}
