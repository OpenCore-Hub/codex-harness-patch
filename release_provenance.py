"""Cross-check release identity against the shipped patch and build metadata."""
import hashlib
import json
from pathlib import Path


def expected(package):
    package = Path(package)
    inner = json.loads((package / 'manifest.json').read_text())
    with (package / 'codex-0.172.0.patch').open('rb') as source:
        patch_sha = hashlib.file_digest(source, 'sha256').hexdigest()
    if inner['patch_sha256'] != patch_sha:
        raise ValueError('Build metadata differs from the shipped patch')
    return {
        'release_id': inner['release_id'],
        'upstream_version': inner['base_version'],
        'upstream_commit': inner['base_commit'],
        'source_archive_sha256': inner['source_archive_sha256'],
        'platform': inner['platform'],
        'text_usage_marker': inner['text_marker'],
        'mcp_structured_key': inner['mcp_structured_key'],
        'patch_sha256': patch_sha,
    }


def verify(package, manifest):
    for field, value in expected(package).items():
        if manifest.get(field) != value:
            raise ValueError('Release metadata mismatch: ' + field)
