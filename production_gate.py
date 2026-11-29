"""Fail-closed evidence checks for current resilience and original Skill runs."""
from pathlib import Path
import base64
import decimal
import hashlib
import json
import re


def read(path):
    return json.loads(Path(path).read_text(), parse_float=decimal.Decimal)


def digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


from runtime.usage_exact import exact


def find(value, item_id, usage):
    if isinstance(value, dict):
        return (value.get('id') == item_id and exact(value.get('usage'), usage)) or any(find(v, item_id, usage) for v in value.values())
    return isinstance(value, list) and any(find(v, item_id, usage) for v in value)


def expected_usage(value):
    if value.get('version') == 'usage.v1':
        return value
    result = []
    for key, quantity in value.items():
        if isinstance(quantity, bool) or not isinstance(quantity, (int, decimal.Decimal, str)):
            continue
        if isinstance(quantity, str) and not ('tokens' in key or key == 'cost'):
            continue
        result.append({'metric': {'prompt_tokens': 'input_tokens', 'completion_tokens': 'output_tokens'}.get(key, key), 'unit': 'token' if 'tokens' in key else ('USD' if key == 'cost' else 'provider_unit'), 'quantity': str(quantity)})
    return {'version': 'usage.v1', 'measurements': result}


def verify_skills(root, binary_sha, not_before=0):
    root = Path(root)
    originals = read(root / 'original-files-sha256.json')
    snapshots = read(root / 'source-snapshots.json')
    require(set(originals) == set(snapshots), 'Original Skill source inventory changed')
    for path, relative in snapshots.items():
        p = (root / relative).resolve()
        require(p.is_relative_to(root.resolve()) and digest(p) == originals[path], 'Original Skill source snapshot changed')
    nonce = read(root / 'capture-config.json')['marker']
    results = []
    for name, model in [('gpt-image', 'black-forest-labs/flux.2-klein-4b'), ('ai-creator-talking-head-video', 'tbc/mischief-1')]:
        out = root / name
        result = read(out / 'result.json')
        require(result['started_at'] >= not_before and result['completed_at'] >= result['started_at'], 'Original Skill evidence predates this build')
        runtime = read(out / 'runtime.json')
        skill = result['skill_path']
        require(Path(skill).is_absolute() and Path(skill).parts[-3:] == ('skills', name, 'SKILL.md'), 'Original Skill canonical directory changed')
        require(result['skill_path'] == skill and runtime['skill_sha256'] == originals[skill], 'Original Skill identity changed')
        require(result['execution_passed'] is True, 'Original Skill execution did not pass: '+name)
        require(runtime['sha256'] == binary_sha and read(out / 'first/binary.json')['sha256'] == binary_sha and read(out / 'restarted/binary.json')['sha256'] == binary_sha, 'Original Skill used another binary')
        require(bool(read(out / 'skill-discovery.json')), 'Original Skill was not discovered')
        http = out / 'http'
        rows = [json.loads(line) for line in (http / 'index.jsonl').read_text().splitlines()]
        posts = [row for row in rows if row['method'] == 'POST']
        require(len(posts) == 1 and (http / 'generation-post-attempted').is_file() and not (http / 'additional-post-blocked').exists(), 'Exactly one bound supplier generation is required')
        require(posts[0]['status'] == (200 if name == 'gpt-image' else 202), 'Supplier generation failed')
        body = read(http / posts[0]['request_body'])
        require(body['model'] == model and nonce in body['prompt'], 'Supplier request is unbound or wrong model')
        upstream = []
        for row in rows:
            require(digest(http / row['request_body']) == row['request_sha256'] and digest(http / row['response_body']) == row['response_sha256'], 'Captured supplier bytes changed')
            try:
                obj = read(http / row['response_body'])
            except (ValueError, UnicodeError):
                continue
            if isinstance(obj, dict) and isinstance(obj.get('usage'), dict):
                upstream.append((row, obj))
        require(len(upstream) == 1, 'Expected exactly one original supplier usage response')
        row, response = upstream[0]
        expected = [expected_usage(response['usage'])]
        item = read(out / 'generation-command-completed.json')
        restored = read(out / 'restored-command.json')
        require(item['id'] == restored['id'] == result['item_id'] and item['exitCode'] == restored['exitCode'] == 0, 'Original Skill command did not complete exactly once')
        require(all(exact(value, expected) for value in [item['usage'], restored['usage'], result['usage']]), 'Usage payload or quantity strings changed')
        require(all(isinstance(m['quantity'], str) for m in expected[0]['measurements']), 'Quantity must remain a string')
        events = [json.loads(line, parse_float=decimal.Decimal) for line in (out / 'first/events.jsonl').read_text().splitlines()]
        completed = [v['params']['item'] for v in events if v.get('method') == 'item/completed' and v.get('params', {}).get('item', {}).get('id') == item['id']]
        require(len(completed) == 1 and exact(completed[0]['usage'], expected), 'Completed event changed or repeated')
        require(any(find(v, item['id'], expected) for v in events), 'History item missing')
        require(any(find(json.loads(line, parse_float=decimal.Decimal), item['id'], expected) for line in (out / 'saved-rollout.jsonl').read_text().splitlines()), 'Persisted rollout changed')
        require(any(v.get('method') == 'thread/tokenUsage/updated' for v in events), 'Main-model usage was not observed separately')
        if name == 'gpt-image':
            require((out / 'generated.png').read_bytes() == base64.b64decode(response['data'][0]['b64_json']), 'Original image artifact changed')
        else:
            projects = list((out / 'projects').iterdir());require(len(projects) == 1, 'Unexpected video project')
            jobs = read(projects[0] / 'jobs.json');require(jobs['paid_submission_attempts'] == 1 and len(jobs['jobs']) == 1, 'Video was submitted more than once')
            job = next(iter(jobs['jobs'].values()));require(job['state'] == 'verified' and job['submission_attempts'] == 1 and job['request_id'] == response['id'] and response['status'] == 'completed', 'Original video job not verified')
            clips = list((projects[0] / 'clips').glob('*.mp4'));downloads = [r for r in rows if '/content?' in r['url']]
            require(len(clips) == len(downloads) == 1 and downloads[0]['status'] == 200 and digest(clips[0]) == downloads[0]['response_sha256'], 'Original video content changed')
            require(body['duration'] == 3 and body['generate_audio'] is False, 'Video scope changed')
            require(base64.b64decode(body['frame_images'][0]['image_url']['url'].split(',', 1)[1]) == (root / 'gpt-image/generated.png').read_bytes(), 'Video did not use the original Skill image')
        artifact = out/'generated.png' if name=='gpt-image' else clips[0]
        decoded = read(out/'media-verification.json')
        require(decoded['passed'] and decoded['decode_exit_code']==0 and decoded['artifact_sha256']==digest(artifact) and any(v['codec_type']=='video' and v.get('width',0)>0 and v.get('height',0)>0 for v in decoded['media']['streams']), 'Original Skill artifact failed full decode')
        results.append({'skill': name, 'model': model, 'generation_posts': 1, 'completed_history_restart_exact': True, 'report_file': name + '/generation-command-completed.json'})
    return results


def verify_mcp_matrix(report, baseline, review=False):
    """Check every pinned identity; repeated OAuth observations are not new assertions."""
    require(report['success'] is True and report['summary']['failed']==0, 'Raw MCP report failed')
    require(report['schemaVersion']==baseline['schemaVersion'], 'MCP report schema changed')
    modes=baseline['requiredModes']
    if review:
        expected={(v['mode'],v['transport']) for v in baseline['requiredCases']}
        require(report['reviewer']==baseline['reviewer'], 'MCP reviewer changed')
    else:
        expected={(mode,transport) for mode in modes for transport in baseline['transports']}
        require(report['versionCheck']['success'] is True and report['modernFeatureEnablement'] is True and report['automaticAuthRequired']==baseline['automaticAuthRequired'], 'MCP execution policy changed')
        for key,value in baseline['officialConformance'].items():
            require(exact(report['officialConformance'][key],value), 'Pinned MCP scenario catalog changed: '+key)
    cases=report['cases']
    require(len(cases)==len(expected) and {(v['mode'],v['transport']) for v in cases}==expected, 'MCP case matrix missing or duplicated')
    def identity(mode,transport,check):
        name=check.get('check_id') or check.get('name')
        require(isinstance(name,str) and name, 'MCP check identity missing')
        name=re.sub(r'#[0-9]+$', '', name) if not check.get('check_id') else name
        if review:return (mode,transport,name)
        require(check.get('source') in {'official','harness','supplemental'}, 'MCP check source missing')
        return (mode,transport,check['source'],check.get('scenario') or '',name)
    required={identity(c['mode'],c['transport'],c) for bucket in ['passing','failing'] for c in baseline['checks'][bucket]}
    observed=set();raw=0;skipped=[]
    for case in cases:
        require(case['success'] is True and case['checks'], 'MCP case failed or empty')
        for check in case['checks']:
            require(check['success'] is True and check.get('status') in {'PASS','SKIP'}, 'MCP raw check failed')
            key=identity(case['mode'],case['transport'],check)
            if check['status']=='PASS':observed.add(key)
            else:skipped.append(key)
            raw+=1
        if not review and case['transport']=='official-http':
            scenarios={c.get('scenario') for c in case['checks'] if c.get('scenario')}
            require(scenarios==set(baseline['officialConformance']['scenarios'][case['mode']]), 'MCP executed scenario missing')
    require(required<=observed, 'MCP required check identity missing: '+str(sorted(required-observed)))
    optional={'sep-2575-client-declares-roots-capability','sep-2575-client-declares-sampling-capability'}
    require(all(key in observed or (not review and key[:4]==('2026-07-28','official-http','official','request-metadata') and key[-1] in optional) for key in skipped), 'Unexpected MCP skipped assertion')
    regression=report['regressionGate']
    require(regression['success'] is True, 'MCP regression gate failed')
    for name in ['configurationErrors','knownFailures','missingChecks','newFailures']:
        require(regression[name]==[], 'MCP regression gate contains '+name)
    if not review:
        require(regression['requiredModes']==modes, 'MCP required modes changed')
        for mode in modes:
            summary=[v for v in report['modeSummaries'] if v['mode']==mode]
            count=sum(sum(c['status']=='PASS' for c in v['checks']) for v in cases if v['mode']==mode)
            require(len(summary)==1 and summary[0]['checks']['passed']==summary[0]['checks']['total']==count, 'MCP observation summary changed')
    return {'observations':raw,'passed_observations':raw-len(skipped),'skipped_observations':len(skipped),'required_identities':len(required),'observed_identities':len(observed),'previous_failures_now_passing':len(baseline['checks']['failing'])}


def verify_native_exports(root, binary_sha, helper_sha, source_files):
    root=Path(root)
    result=read(root/'result.json')
    require(result['passed'] and result['binary_sha256']==binary_sha and result['helper_sha256']==helper_sha, 'Native release identity changed')
    require(set(result['profiles'])=={'stable','experimental'}, 'Both schema profiles are required')
    total=0
    for profile in ['stable','experimental']:
        details=result['profiles'][profile]
        require(details['precomputed_sha256']==source_files['codex-rs/app-server-protocol/schema/precomputed/app-server-exports-'+profile+'.json.zst'], 'Schema source binding changed')
        inventory=read(root/(profile+'-inventory.json'))
        directory=root/('schema-'+profile)
        actual={str(p.relative_to(directory)):digest(p) for p in directory.rglob('*') if p.is_file()}
        require(actual and actual==inventory['actual']==inventory['expected'] and len(actual)==details['files_compared'] and details['exact_file_set_and_bytes'], 'Native schema file set or bytes changed')
        total+=len(actual)
    require(total==result['schema_files_compared'] and result['actual_native_schema_matches_checked_source'], 'Native schema comparison incomplete')
    require({step['step'] for step in result['steps'] if step['exit_code']==0}=={'cli-signature','helper-signature','version','schema-stable','schema-experimental'}, 'Native signature/schema checks incomplete')


def verify_capture_tests(log):
    # Subprocess fixtures print their own libtest summaries before the outer
    # harness. Qualification belongs to the final outer summary, never a child.
    summaries = re.findall(r'test result: ok\. (\d+) passed; 0 failed;', log)
    require('test result: FAILED.' not in log and summaries and int(summaries[-1]) >= 27, 'Capture fault injection failed or incomplete')


def verify_continuous_hour(root, build, source_files):
    """A restart exercise cannot stand in for one host's full-hour resource trend."""
    root = Path(root)
    result = read(root / 'result.json')
    require(result['passed'] is True and result['elapsed_seconds'] >= 3600 and result['continuous_host_hour'] is True and result['restart_interval_seconds'] >= 3600, 'Continuous native host hour missing or replaced by restarts')
    require(result['actual_full_native_processes'] == 4 and result['binary_sha256'] == build['binary_sha256'] and result['sdk_sha256'] == source_files['sdk/python/src/openai_codex/usage_reporter.py'] and result['source_files_sha256'] == build['source_manifest_sha256'], 'Continuous host hour belongs to another build')
    require(result['limits_overridden'] is False and result['default_retention_seconds'] == 604800 and result['ip_egress_denied_by_sandbox'] is True and result['provider_requests'] == result['model_turns'] == 0, 'Continuous host hour changed defaults or called a provider')
    require(result['completed_history_and_all_restarts_exact'] is True and result['rss_growth_kib'] < 262144 and result['fd_growth'] < 32 and len(result['results']) == 4 and all(r['passed'] and r['calls'] >= 100 for r in result['results']), 'Continuous host resource or history qualification failed')
    samples = [json.loads(line, parse_float=decimal.Decimal) for line in (root / 'samples.jsonl').read_text().splitlines()]
    require(len(samples) >= 170 and samples[-1]['elapsed_seconds'] >= 3500, 'Continuous host resource samples incomplete')
    original_pids = {str(i): read(root / ('worker-'+str(i)+'-host-0') / 'binary.json')['pid'] for i in range(4)}
    require(len(set(original_pids.values())) == 4, 'Continuous hosts are not four distinct processes')
    for i in range(4):
        first = read(root / ('worker-'+str(i)+'-host-0') / 'binary.json')
        second = read(root / ('worker-'+str(i)+'-host-1') / 'binary.json')
        require(first['sha256'] == second['sha256'] == build['binary_sha256'] and second['time'] - first['time'] >= 3600, 'Continuous native host did not survive a full hour')
    for sample in samples:
        require(sample['spool_entries'] < 50000 and sample['spool_bytes'] < 268435456, 'Continuous spool resource ceiling exceeded')
        for row in sample['resources']:
            # The required post-load restart is allowed only after the full
            # 3600-second workload. Resource ceilings still apply during it.
            require((sample['elapsed_seconds'] >= 3600 or row['pid'] == original_pids[str(row['worker'])]) and 0 < row['rss_kib'] < 1048576 and 0 < row['fds'] < 256, 'Continuous host was replaced or exceeded resource ceiling')
    for i in range(4):
        rows = [row for sample in samples if sample['elapsed_seconds'] < 3600 for row in sample['resources'] if str(row['worker']) == str(i)]
        require(len(rows) >= 160, 'Continuous host resource observation missing')
        stable = rows[3:]
        require(max(r['rss_kib'] for r in stable) - min(r['rss_kib'] for r in stable) < 262144 and max(r['fds'] for r in stable) - min(r['fds'] for r in stable) < 32, 'Continuous observed resource growth exceeded limit')
    return result



def verify_resource_observations(root, full_process=False, expected_binary=None):
    samples=[json.loads(line) for line in (Path(root)/'samples.jsonl').read_text().splitlines()]
    minimum=170 if full_process else 350
    require(len(samples)>=minimum and samples[-1]['elapsed_seconds']>=3500, 'Resource observation coverage incomplete')
    require(all(b['elapsed_seconds']>a['elapsed_seconds'] for a,b in zip(samples,samples[1:])), 'Resource observation clock did not advance')
    if full_process:
        counts={str(i):0 for i in range(4)};allowed={};by_pid={}
        for worker in counts:
            hosts=[read(path) for path in Path(root).glob('worker-'+worker+'-host-*/binary.json')]
            require(hosts and (expected_binary is None or all(host['sha256']==expected_binary for host in hosts)), 'Full-process host binary binding missing or changed')
            allowed[worker]={host['pid'] for host in hosts}
        for sample in samples:
            seen=set();pids=set()
            for row in sample['resources']:
                worker=str(row['worker'])
                require(worker in counts and worker not in seen and 0<row['rss_kib']<1048576 and 0<row['fds']<256, 'Invalid full-process resource observation')
                require(row['pid'] in allowed[worker] and row['pid'] not in pids, 'Full-process observed PID does not match actual hosts')
                counts[worker]+=1;seen.add(worker);pids.add(row['pid']);by_pid.setdefault((worker,row['pid']),[]).append(row)
        require(all(n>=160 for n in counts.values()), 'Full-process resource observations missing a worker')
        for rows in by_pid.values():
            stable=rows[3:]
            if len(rows)>4:
                require(max(row['rss_kib'] for row in stable)-min(row['rss_kib'] for row in stable)<262144 and max(row['fds'] for row in stable)-min(row['fds'] for row in stable)<32, 'Full-process observed resource growth exceeded limits')
    else:
        require(all(0<row['rss_kib']<1048576 and 0<row['open_fds']<256 for row in samples), 'Invalid capture resource observation')
        stable=[row for row in samples if row['elapsed_seconds']>=60]
        require(max(row['rss_kib'] for row in stable)-min(row['rss_kib'] for row in stable)<65536 and max(row['open_fds'] for row in stable)-min(row['open_fds'] for row in stable)<32, 'Capture resource growth exceeded limits')


ACTIVATION_TESTS = frozenset([
 'test_kill_each_activation_phase_recovers_without_mixing_history',
 'test_install_copy_failure_leaves_selector_and_launcher_unchanged',
 'test_interrupted_immutable_copy_is_cleaned_before_reinstall',
 'test_profile_alias_is_rejected_without_touching_history',
 'test_two_installers_serialize_and_leave_one_complete_deployment',
 'test_missing_execute_bit_is_rejected_before_install_and_activation',
 'test_installed_permission_loss_is_rejected_before_activation',
])

def verify_activation_tests(text):
    # Bind the required identities as well as the count: replacing a permission
    # regression with an unrelated passing test must not qualify a release.
    rows = re.findall(r'^(test_\w+) \(test_activation_transaction\.ActivationTransactions\.\1\) \.\.\. ok$', text, re.M)
    summaries = re.findall(r'^Ran (\d+) tests? in [^\n]+$', text, re.M)
    require(len(rows) == len(ACTIVATION_TESTS) and set(rows) == ACTIVATION_TESTS
            and summaries == [str(len(ACTIVATION_TESTS))]
            and text.rstrip().endswith('\nOK')
            and not re.search(r'^(?:FAILED|ERROR:|FAIL:)|\.\.\. (?:skipped|FAIL|ERROR)', text, re.M),
            'Activation fault suite failed, skipped or incomplete')


def verify(root, build, source_files):
    root = Path(root)
    receipt = read(root / 'production.json')
    require(receipt['format'] == 'production.v1' and receipt['binary_sha256'] == build['binary_sha256'] and receipt['patch_sha256'] == build['patch_sha256'], 'Production evidence belongs to another build')
    actual = {str(p.relative_to(root)): digest(p) for p in root.rglob('*') if p.is_file() and p != root / 'production.json'}
    require(actual == receipt['files'], 'Production evidence inventory changed')
    verify_continuous_hour(root / 'continuous-process-hour', build, source_files)
    full = read(root / 'full-process-soak/result.json')
    require(full['passed'] is True and full['elapsed_seconds'] >= 3600 and full['actual_full_native_processes'] == 4, 'Full-process wall-clock soak missing or incomplete')
    require(full['binary_sha256'] == build['binary_sha256'] and full['sdk_sha256'] == source_files['sdk/python/src/openai_codex/usage_reporter.py'] and full['source_files_sha256'] == build['source_manifest_sha256'], 'Full-process soak is bound to another build')
    require(full['default_retention_seconds'] == 604800 and full['limits_overridden'] is False and full['ip_egress_denied_by_sandbox'] is True and full['model_turns'] == full['provider_requests'] == 0, 'Full-process soak changed defaults or used external calls')
    require(full['completed_history_and_all_restarts_exact'] is True and full['rss_growth_kib'] < 262144 and full['fd_growth'] < 32 and len(full['results']) == 4 and all(r['passed'] and r['calls'] >= 100 and r['restarts'] >= 3 for r in full['results']), 'Full-process resource or restart qualification failed')
    verify_resource_observations(root/'full-process-soak',full_process=True,expected_binary=build['binary_sha256'])
    full_root = root / 'full-process-soak'
    expected = read(full_root/'expected-items.json')
    require(set(expected) == {'0','1','2','3'}, 'Full-process worker set incomplete')
    for worker in expected.values():
        rollouts = list((full_root/'home/sessions').rglob('*'+worker['thread']+'*.jsonl'))
        require(len(rollouts) == 1, 'Full-process durable history missing or ambiguous')
        terminal = {}
        for line in rollouts[0].read_text().splitlines():
            value = json.loads(line, parse_float=decimal.Decimal)
            event = value.get('payload', {})
            if value.get('type') == 'event_msg' and event.get('type') == 'item_completed':
                item = event['item']
                require(item['id'] not in terminal, 'Full-process history duplicated a terminal item')
                terminal[item['id']] = item
        require(set(terminal) == set(worker['items']) and all(exact(terminal[key].get('usage'), usage) for key,usage in worker['items'].items()), 'Full-process persisted reports missing or changed')
    stream = read(root/'stream-markers/result.json')
    require(stream['passed'] is True and stream['binary_sha256'] == build['binary_sha256'] and stream['sdk_sha256'] == source_files['sdk/python/src/openai_codex/usage_reporter.py'] and stream['provider_requests'] == stream['model_turns'] == 0, 'Raw stream capture regression failed or used another build')
    require({v['channel'] for v in stream['results']} == {'stdout','stderr','socket'} and all(v['passed'] and v['history_exact'] and v['restart_exact'] and exact(v['usage'],v['expected']) for v in stream['results']), 'A noisy-output channel lost reports')
    unified=read(root/'unified-markers/result.json')
    require(unified['passed'] is True and unified['binary_sha256']==build['binary_sha256'] and unified['sdk_sha256']==source_files['sdk/python/src/openai_codex/usage_reporter.py'] and unified['real_model_calls']==unified['provider_generation_requests']==0 and unified['history_restart_exact'] is True, 'Real exec_command stream/restart regression failed')
    combinations={(snap,tty,channel) for snap in [False,True] for tty in [False,True] for channel in ['stdout','stderr','socket']}
    require(len(unified['results'])==12 and {(r['snapshot_enabled'],r['tty'],r['channel']) for r in unified['results']}==combinations and all(r['passed'] and exact(r['item']['usage'],unified['expected']) for r in unified['results']), 'exec_command capture mode missing or changed')
    capacity=(root/'capacity-retirement-tests.log').read_text()
    require('Ran 5 tests' in capacity and capacity.rstrip().endswith('OK'), 'Confirmed-ticket retirement regression failed')
    module = read(root / 'capture-module/build.json')
    require(module['exit_code'] == module['tests_exit_code'] == 0 and module['source_sha256'] == source_files['codex-rs/core/src/usage_capture.rs'] and module['tests_source_sha256'] == source_files['codex-rs/core/src/usage_capture_tests.rs'], 'Fault injection does not match the checked source')
    require(module['marker_source_sha256'] == source_files['codex-rs/core/src/usage_marker_capture.rs'], 'Marker capture fault injection source mismatch')
    log = (root / 'capture-module/tests.log').read_text()
    verify_capture_tests(log)
    for name, count in [('transaction-tests.log',5),('bundled-sdk-fault-tests.log',16)]:
        text=(root/name).read_text()
        require(('Ran '+str(count)+' tests') in text and text.rstrip().endswith('OK'),'Transaction/install/SDK fault suite failed: '+name)
    verify_activation_tests((root/'activation-tests.log').read_text())
    sdk = (root / 'receipt-tests.log').read_text()
    require('Ran 16 tests' in sdk and sdk.rstrip().endswith('OK'), 'SDK receipt fault injection failed')
    soak = read(root / 'soak/result.json')
    require(soak['passed'] is True and soak['exit_code'] == 0 and soak['elapsed_seconds'] >= 3600 and soak['producers'] == 4 and soak['source_binding_unchanged'] is True and soak['rss_growth_kib'] < 65536 and soak['fd_growth'] < 32, 'Full-hour soak failed or incomplete')
    verify_resource_observations(root/'soak')
    binding = read(root / 'soak/binding.json')
    for suffix in ['codex-rs/core/src/usage_capture.rs', 'codex-rs/core/src/usage_capture_limits.rs', 'codex-rs/core/src/usage_capture_tests.rs', 'sdk/python/src/openai_codex/usage_reporter.py']:
        matched = [h for p, h in binding.items() if p.endswith('/' + suffix)]
        require(matched == [source_files[suffix]], 'Soak used another source/SDK')
    require('test result: ok. 1 passed; 0 failed;' in (root / 'soak/test.log').read_text(), 'Soak completion result missing')
    completed_soak=re.search(r'SOAK elapsed_seconds=(\d+) acknowledged_reports=(\d+) producers=4 payload_exact=true',(root/'soak/test.log').read_text())
    require(completed_soak is not None and int(completed_soak[1])>=3600 and int(completed_soak[2])>1000,'Soak load or actual child duration was reduced')
    import datetime
    crash = read(root / 'crash/result.json')
    require(crash['passed'] and crash['binary_sha256'] == build['binary_sha256'] and crash['sdk_sha256'] == source_files['sdk/python/src/openai_codex/usage_reporter.py'] and crash['sigkill_with_unread_ack'] and crash['uncertain_receipt_recovered_after_both_restarts'] and crash['metered_provider_generations'] == 0, 'Native SIGKILL/uncertain ACK recovery failed')
    ticket = read(root / 'crash/prepared-ticket.json');native_receipt = read(root / 'crash/native-receipt.json')
    require(ticket['report_id'] == native_receipt['report_id'] and exact(native_receipt['payload'], ticket['payload']) and native_receipt['sequence'] == 2, 'Original uncertain receipt changed')
    first = read(root / 'crash/recovered-1.json');second = read(root / 'crash/recovered-2.json')
    require(first['id'] == second['id'] == crash['item_id'] and exact(first['usage'], [ticket['payload'], None, ticket['payload']]) and exact(second['usage'], first['usage']), 'SIGKILL history changed or duplicated reports')
    verify_native_exports(root/'native-release', build['binary_sha256'], build['helper_sha256'], source_files)
    quota = read(root/'quota-completion/result.json')
    require(quota['passed'] and quota['binary_sha256']==build['binary_sha256'] and quota['sdk_sha256']==source_files['sdk/python/src/openai_codex/usage_reporter.py'] and quota['checkpoint_capacity_rejected'] and quota['full_completed_item_preserved_after_two_restarts'] and quota['committed_journal_cleanup_confirmed'] and quota['provider_generations']==0, 'Native completion under capacity pressure failed')
    original=read(root/'quota-completion/completed.json')
    require(original['status']=='completed' and original['exitCode']==0 and 'checkpoint failed' in (root/'quota-completion/pressure-events.json').read_text(), 'Completion quota rejection was not exercised')
    closed=root/'quota-completion/closed-receipts'
    require(read(closed/'closed.json')['closed_at_ms']>0 and not (closed/'origin.json').exists() and not (closed/'completion.json').exists(), 'Committed journal was not closed')
    reports=[read(p) for p in closed.glob('report-*.json')]
    reports.sort(key=lambda report:report['sequence'])
    require([report['sequence'] for report in reports]==[0,1] and exact([report['payload'] for report in reports], original['usage']), 'Closed receipts changed')
    for restart in [1,2]:
        require(exact(read(root/f'quota-completion/restored-{restart}.json'), original) and read(root/f'quota-completion/restart-{restart}/binary.json')['sha256']==build['binary_sha256'], 'Committed completion changed during journal recovery')
    saved=[read_value for line in (root/'quota-completion/saved-rollout.jsonl').read_text().splitlines() for read_value in [json.loads(line,parse_float=decimal.Decimal)]]
    final_items=[row['payload']['item'] for row in saved if row.get('type')=='event_msg' and row.get('payload',{}).get('type')=='item_completed' and row['payload'].get('item',{}).get('id')==original['id']]
    require(len(final_items)==1 and final_items[0]['status']=='completed' and exact(final_items[0]['usage'],original['usage']), 'Recovery appended a second terminal item or changed acknowledged usage')
    suite = read(root / 'sdk/test-results.json');runner = read(root / 'sdk/runner.json')
    require(runner['exit_code'] == 0 and runner['binary_sha256'] == build['binary_sha256'] and suite['numFailedTests'] == 0 and suite['numPassedTests'] == suite['numTotalTests'] == 49 and suite['numPendingTests'] == 0, 'Full current SDK suite failed or was filtered')
    import sdk_source_binding
    expected_sources=sdk_source_binding.selected(source_files)
    require(runner.get('source_binding') == expected_sources, 'SDK qualification used another test source inventory')
    sdk_source_binding.verify(root/'sdk/source-snapshot',expected_sources)
    conformance = list((root / 'sdk').glob('codex-mcp-conformance-*.json'));review = list((root / 'sdk').glob('codex-mcp-review-*.json'))
    require(len(conformance) == len(review) == 1, 'Full MCP reports missing or ambiguous')
    conformance = read(conformance[0]);review = read(review[0])
    require(conformance['success'] and all(case['success'] and all(check['success'] for check in case['checks']) for case in conformance['cases']), 'MCP conformance failure')
    baselines=root/'mcp-baselines'
    for name in ['regression-baseline-v1.json','review-regression-baseline-v1.json']:
        require(digest(baselines/name)==source_files['scripts/mcp_conformance/'+name], 'Official MCP baseline changed')
    matrix=verify_mcp_matrix(conformance,read(baselines/'regression-baseline-v1.json'))
    review_matrix=verify_mcp_matrix(review,read(baselines/'review-regression-baseline-v1.json'),review=True)
    require(review['success'] and review['summary']['failed'] == 0 and review['summary']['passed'] == review['summary']['total'] == 186 and review['summary']['casesPassed'] == review['summary']['casesTotal'] == 21, 'MCP boundary matrix failed or was reduced')
    for mode in ['app','cli']:
        auth = read(root / ('http-oauth-' + mode) / 'result.json')
        require(auth['passed'] and auth['binary_sha256'] == build['binary_sha256'] and auth['pkce_verified'] and auth['external_media_generations'] == 0, 'HTTP/OAuth acceptance failed')
    skills = verify_skills(root / 'original-skills', build['binary_sha256'], datetime.datetime.fromisoformat(build['created_at']).timestamp())
    return {'passed': True, 'full_hour_soak': True, 'receipt_fault_injection': True, 'original_skills': skills, 'native_sigkill_unread_ack_recovery': True, 'sdk_tests': 49, 'mcp_http_oauth_checks': matrix['passed_observations'], 'mcp_optional_skipped_observations': matrix['skipped_observations'], 'mcp_required_identities': matrix['required_identities'], 'mcp_old_failures_fixed': matrix['previous_failures_now_passing'], 'mcp_boundary_checks': 186}
