import hashlib,json
def provenance(path,release):
 patch=path/'codex-0.172.0.patch';patch.write_bytes(b'synthetic patch, not a release\n')
 inner={'release_id':release,'base_version':'0.172.0','base_commit':'synthetic','source_archive_sha256':'synthetic-source','platform':'macos-arm64','text_marker':'CODEX_EXTERNAL_MODEL_USAGE_V1=','mcp_structured_key':'codex_external_model_usage_v2','patch_sha256':hashlib.sha256(patch.read_bytes()).hexdigest()}
 (path/'manifest.json').write_text(json.dumps(inner))
 return {'release_id':release,'upstream_version':inner['base_version'],'upstream_commit':inner['base_commit'],'source_archive_sha256':inner['source_archive_sha256'],'platform':inner['platform'],'text_usage_marker':inner['text_marker'],'mcp_structured_key':inner['mcp_structured_key'],'patch_sha256':inner['patch_sha256']}
