"""Single-host, crash-recoverable publication of an immutable tree and controls.

The journal and kernel lock live beside the immutable bundle. Recovery rolls
forward only verified staged bytes; corruption retains the journal and backups.
This module never changes acceptance evidence or usage contents.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import time
import uuid


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_bytes(path, data, mode=0o600):
    path = Path(path)
    tmp = path.with_name('.' + path.name + '-' + uuid.uuid4().hex)
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        sync(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def stamp(path):
    path = Path(path)
    mode = path.lstat().st_mode
    if stat.S_ISLNK(mode):
        return {'kind': 'link', 'target': os.readlink(path)}
    if stat.S_ISREG(mode):
        h = hashlib.sha256()
        with path.open('rb') as f:
            for b in iter(lambda: f.read(1048576), b''):
                h.update(b)
        return {'kind': 'file', 'sha256': h.hexdigest(), 'mode': stat.S_IMODE(mode)}
    if stat.S_ISDIR(mode):
        return {'kind': 'tree', 'files': {str(p.relative_to(path)): stamp(p) for p in sorted(path.rglob('*')) if not p.is_dir() or p.is_symlink()}}
    raise RuntimeError('Unsupported transaction entry')


def durable(path):
    if path.is_symlink():
        sync(path.parent)
    elif path.is_dir():
        for p in path.iterdir():
            durable(p)
        sync(path)
    else:
        sync(path)


def _paths(root):
    root = Path(root).resolve()
    name = '.' + root.name + '-publication'
    return root, root.parent / (name + '.lock'), root.parent / (name + '.json')


@contextmanager
def locked(root, timeout=30):
    root, lock, journal = _paths(root)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError('Another maintenance transaction holds the publication lock')
                time.sleep(0.05)
        recover(root)
        # Only the exclusive owner prepares publication work. Without a live
        # journal these root-specific private directories are abandoned work.
        for prefix in ['.' + root.name + '-txn-', '.' + root.name + '-work-']:
            for orphan in root.parent.glob(prefix + '*'):
                if orphan.is_symlink() or not orphan.is_dir() or orphan.stat().st_uid != os.getuid():
                    raise RuntimeError('Unexpected abandoned transaction path')
                _remove(orphan)
        yield
    finally:
        os.close(fd)  # Kernel releases the lock even after SIGKILL.


def _remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def recover(root, checkpoint=lambda phase: None):
    root, _, journal = _paths(root)
    if not journal.exists():
        return False
    record = json.loads(journal.read_text())
    if record.get('format') != 1 or record.get('root') != str(root):
        raise RuntimeError('Invalid publication journal; retained for inspection')
    stage = root.parent / record['stage']
    if stage.parent != root.parent or not stage.name.startswith('.' + root.name + '-txn-'):
        raise RuntimeError('Invalid transaction stage')
    for i, row in enumerate(record['entries']):
        rel = Path(row['destination'])
        if rel.is_absolute() or '..' in rel.parts or rel == Path('.'):
            raise RuntimeError('Invalid publication destination')
        dest = root / rel
        if dest.parent.resolve() != dest.parent.absolute():
            raise RuntimeError('Publication destination parent is a symlink')
        incoming, backup = stage / ('new-' + str(i)), stage / ('old-' + str(i))
        if os.path.lexists(dest) and stamp(dest) == row['expected']:
            continue
        if not os.path.lexists(incoming) or stamp(incoming) != row['expected']:
            raise RuntimeError('Staged publication changed; journal and backups retained')
        if os.path.lexists(dest):
            if os.path.lexists(backup):
                raise RuntimeError('Conflicting publication target; journal retained')
            if stamp(dest) != row['previous']:
                raise RuntimeError('Publication target changed concurrently')
            os.replace(dest, backup)
            sync(dest.parent)
            sync(stage)
            checkpoint('backup-' + str(i))
        elif row['previous'] is not None and not os.path.lexists(backup):
            raise RuntimeError('Original publication target missing')
        os.replace(incoming, dest)
        sync(dest.parent)
        sync(stage)
        checkpoint('replace-' + str(i))
    # All entries are durable before the journal is removed. Stale completed
    # staging directories are harmless; no future operation consults them.
    checkpoint('committed')
    journal.unlink()
    sync(journal.parent)
    _remove(stage)
    sync(stage.parent)
    return True


def publish(root, replacements, checkpoint=lambda phase: None):
    """Called under locked(root). Sources are copied, never consumed or modified."""
    root, _, journal = _paths(root)
    if journal.exists():
        raise RuntimeError('Recover the preceding transaction before publishing')
    stage = root.parent / ('.' + root.name + '-txn-' + uuid.uuid4().hex)
    stage.mkdir(mode=0o700)
    entries = []
    try:
        for i, (relative, source) in enumerate(replacements):
            rel = Path(relative)
            if rel.is_absolute() or '..' in rel.parts or rel == Path('.'):
                raise ValueError('Invalid publication destination')
            dest = root / rel
            incoming = stage / ('new-' + str(i))
            source = Path(source)
            if source.is_symlink():
                incoming.symlink_to(os.readlink(source))
            elif source.is_dir():
                shutil.copytree(source, incoming, symlinks=False)
            else:
                shutil.copy2(source, incoming)
            durable(incoming)
            entries.append({'destination': str(rel), 'expected': stamp(incoming), 'previous': stamp(dest) if os.path.lexists(dest) else None})
        sync(stage)
        atomic_bytes(journal, json.dumps({'format': 1, 'root': str(root), 'stage': stage.name, 'entries': entries}, separators=(',', ':')).encode())
        checkpoint('prepared')
        return recover(root, checkpoint)
    except BaseException:
        if not journal.exists():
            _remove(stage)
        raise


def inventory_bytes(root, replacements, tool_version):
    """Build both outer manifests for the intended post-transaction file tree."""
    root = Path(root)
    rows = {}
    def row(relative, source):
        mode = source.lstat().st_mode
        if not stat.S_ISREG(mode):
            raise RuntimeError('Release inventory requires regular files')
        rows[str(relative)] = {'path': str(relative), 'bytes': source.stat().st_size, 'sha256': stamp(source)['sha256']}
    for path in sorted(root.rglob('*')):
        if path.is_file() and str(path.relative_to(root)) not in ['MANIFEST.json', 'SHA256SUMS']:
            row(path.relative_to(root), path)
    for destination, source in replacements:
        destination, source = Path(destination), Path(source)
        prefix = str(destination)
        rows = {name: value for name, value in rows.items() if name != prefix and not name.startswith(prefix + '/')}
        if source.is_dir():
            for path in sorted(source.rglob('*')):
                if path.is_file():
                    row(destination / path.relative_to(source), path)
        else:
            row(destination, source)
    files = [rows[name] for name in sorted(rows)]
    manifest = (json.dumps({'format': 1, 'tool_version': tool_version, 'files': files}, indent=2) + '\n').encode()
    checks = [(r['path'], r['sha256']) for r in files] + [('MANIFEST.json', hashlib.sha256(manifest).hexdigest())]
    sums = ''.join(h + '  ' + name + '\n' for name, h in sorted(checks)).encode()
    return manifest, sums
