"""Obtain the pinned upstream tree without executing a repository worktree.

Git is a transport, not the source of trust: archive entries must also match the
shipped, hash-pinned upstream archive before the ordinary patch checks run.
"""
from pathlib import Path, PurePosixPath
import hashlib
import os
import shutil
import signal
import subprocess
import tarfile
import tempfile
import uuid
import transaction

OFFICIAL_REPOSITORY = 'https://github.com/openai/codex.git'
TIMEOUT_SECONDS = 300

class SourceError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def git_run(args, *, cwd=None, output=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1')
    argv = ['git', '-c', 'core.hooksPath=' + os.devnull,
            '-c', 'protocol.allow=never', '-c', 'protocol.https.allow=always',
            '-c', 'credential.helper=', '-c', 'core.askPass=',
            '-c', 'http.followRedirects=false', '-c', 'http.sslVerify=true', *args]
    # Disk-backed stderr avoids unbounded subprocess output in memory. Do not
    # echo network stderr, which may include credentials from a proxy URL.
    with tempfile.TemporaryFile() as err:
        try:
            with subprocess.Popen(argv, cwd=cwd, env=env, stdout=output or subprocess.PIPE,
                                  stderr=err, start_new_session=True) as process:
                try:
                    stdout, _ = process.communicate(timeout=TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate()
                    raise
                r = subprocess.CompletedProcess(argv, process.returncode, stdout)
        except subprocess.TimeoutExpired:
            raise SourceError('SOURCE_GIT_TIMEOUT', 'Git source acquisition timed out') from None
        except OSError:
            raise SourceError('SOURCE_GIT_UNAVAILABLE', 'Cannot execute Git for source acquisition') from None
    if r.returncode:
        raise SourceError('SOURCE_GIT_FAILED', 'Git source command failed: ' + args[0])
    return r.stdout.decode('utf-8').strip() if output is None else None


def archive_identity(path):
    """Compare paths, entry types, permissions, links and regular-file bytes.

    Ignore compression and archive timestamps, which vary between Git versions.
    Reject unsafe/duplicate paths before handing the archive to an extractor.
    """
    entries = {}
    with tarfile.open(path) as archive:
        for member in archive:
            name = member.name.rstrip('/')
            p = PurePosixPath(name)
            if not name or p.is_absolute() or '..' in p.parts or str(p) != name or name in entries:
                raise SourceError('SOURCE_ARCHIVE_INVALID', 'Unsafe or duplicate upstream archive path')
            if member.isfile():
                with archive.extractfile(member) as stream:
                    content = hashlib.file_digest(stream, 'sha256').hexdigest()
            elif member.isdir():
                content = None
            elif member.issym():
                content = member.linkname
                target = PurePosixPath(content)
                if target.is_absolute() or '..' in target.parts:
                    raise SourceError('SOURCE_ARCHIVE_INVALID', 'Unsafe upstream archive symlink')
            else:
                raise SourceError('SOURCE_ARCHIVE_INVALID', 'Unsupported upstream archive entry')
            entries[name] = (member.type.decode('ascii'), member.mode, member.size, content)
    return entries


def default_cache():
    return Path(os.environ.get('XDG_CACHE_HOME', str(Path.home() / '.cache'))) / 'codex-usage-maintainer' / 'upstream.git'


def acquire(mode, bundled_archive, commit, destination, cache=None):
    if mode not in ('bundled', 'git'):
        raise SourceError('SOURCE_MODE_INVALID', 'Source mode must be bundled or git')
    if mode == 'bundled':
        if cache is not None:
            raise SourceError('SOURCE_OPTIONS_INVALID', '--git-cache requires --source-mode git')
        return Path(bundled_archive), {'mode': 'bundled', 'base_commit': commit}
    if len(commit) != 40 or any(c not in '0123456789abcdef' for c in commit):
        raise SourceError('SOURCE_COMMIT_INVALID', 'An exact pinned Git commit is required')
    raw = Path(cache) if cache is not None else default_cache()
    if raw.is_symlink():
        raise SourceError('SOURCE_CACHE_INVALID', 'Git cache must not be a symlink')
    cache = raw.resolve()
    cache.parent.mkdir(parents=True, exist_ok=True)
    # Shared across independently unpacked maintenance tools as well as commands
    # in this tool. Incomplete clones are private and never published as caches.
    with transaction.locked(cache):
        if cache.is_symlink() or (cache.exists() and any(p.is_symlink() for p in cache.rglob('*'))):
            raise SourceError('SOURCE_CACHE_INVALID', 'Git cache entries must not be symlinks')
        cloned = not cache.exists()
        if cloned:
            temporary = cache.with_name('.' + cache.name + '-work-' + uuid.uuid4().hex)
            try:
                git_run(['clone', '--bare', '--depth=1', '--single-branch', '--', OFFICIAL_REPOSITORY, str(temporary)])
                os.replace(temporary, cache)
                transaction.sync(cache.parent)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
        if not cache.is_dir() or git_run(['rev-parse', '--is-bare-repository'], cwd=cache) != 'true':
            raise SourceError('SOURCE_CACHE_INVALID', 'Git cache must be a bare repository')
        if git_run(['remote', 'get-url', '--all', 'origin'], cwd=cache) != OFFICIAL_REPOSITORY:
            raise SourceError('SOURCE_REMOTE_MISMATCH', 'Git cache origin differs from the official repository')
        if any((cache / 'objects/info' / name).exists() for name in ('alternates', 'http-alternates')):
            raise SourceError('SOURCE_CACHE_INVALID', 'Git cache object alternates are not supported')
        # FETCH_HEAD and the default branch never choose the build revision.
        git_run(['fetch', '--depth=1', '--no-tags', '--no-recurse-submodules', 'origin', commit], cwd=cache)
        actual = git_run(['rev-parse', '--verify', commit + '^{commit}'], cwd=cache)
        if actual != commit:
            raise SourceError('SOURCE_COMMIT_MISMATCH', 'Fetched commit differs from the pinned commit')
        destination = Path(destination)
        try:
            with destination.open('xb') as output:
                git_run(['archive', '--format=tar', commit], cwd=cache, output=output)
            if archive_identity(destination) != archive_identity(bundled_archive):
                raise SourceError('SOURCE_TREE_MISMATCH', 'Fetched tree differs from the pinned bundled upstream source')
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
    return destination, {'mode': 'git', 'repository': OFFICIAL_REPOSITORY,
                         'base_commit': commit, 'cache': str(cache),
                         'cache_action': 'clone_and_fetch' if cloned else 'fetch',
                         'matches_bundled_tree': True}
