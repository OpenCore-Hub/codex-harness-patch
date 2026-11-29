"""Supplemental capture concurrency/fault tests, compiled against checked Rust source."""
SOURCE = r"""#[test]
fn usage_capture_concurrent_python_reports_keep_all_receipt_boundaries() {
    use std::collections::HashMap;
    let home=tempfile::tempdir().unwrap();
    let thread=codex_protocol::ThreadId::new();
    let call=uuid::Uuid::new_v4().to_string();
    let mut env=HashMap::new();
    usage_capture::prepare_command(home.path(),thread,"turn",&call,&["true".into()],
      codex_utils_path_uri::PathUri::parse(&format!("file://{}",home.path().display())).unwrap(),
      codex_protocol::protocol::ExecCommandSource::UnifiedExecStartup,&mut env).unwrap();
    let sdk=std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../sdk/python/src/openai_codex/usage_reporter.py");
    let output=std::process::Command::new("python3").arg("-c").arg(r#"
import sys,importlib.util,json,concurrent.futures
spec=importlib.util.spec_from_file_location('usage_reporter',sys.argv[1]);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
r=m.Reporter.from_env();r.ensure_ready()
def report(i):
 return [r.report({'version':'usage.v1','measurements':[{'metric':'tokens','unit':'token','quantity':str(i)}]}),i]
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool: print(json.dumps(list(pool.map(report,range(32)))))
"#).arg(sdk).envs(env).output().unwrap();
    assert!(output.status.success(),"{}",String::from_utf8_lossy(&output.stderr));
    let receipts:Vec<(usize,usize)>=serde_json::from_slice(&output.stdout).unwrap();
    let values=usage_capture::finish(thread,&call).unwrap().unwrap().0;
    assert_eq!(values.len(),32);
    let mut sequences=receipts.iter().map(|v|v.0).collect::<Vec<_>>();sequences.sort();
    assert_eq!(sequences,(0..32).collect::<Vec<_>>());
    for (sequence,index) in receipts {
      assert_eq!(values[sequence]["measurements"][0]["quantity"],index.to_string());
    }
}

#[test]
#[ignore = "Diagnostic pressure only; never substitutes for the full-hour gate"]
fn usage_capture_diagnostic_pressure() {
    use std::{collections::HashMap,io::{Read,Write},sync::Arc};
    let home=Arc::new(tempfile::tempdir().unwrap());
    std::fs::write(home.path().join("usage-limits.json"),br#"{"retention_seconds":2}"#).unwrap();
    let start=std::time::Instant::now();let mut workers=Vec::new();
    for index in 0..16 {let home=Arc::clone(&home);
        workers.push(std::thread::Builder::new().name(format!("spool-diagnostic-{index}")).spawn(move||{
            while start.elapsed()<std::time::Duration::from_secs(120) {
                let thread=codex_protocol::ThreadId::new();let call=uuid::Uuid::new_v4().to_string();let mut env=HashMap::new();
                usage_capture::prepare_command(home.path(),thread,"diagnostic",&call,&["true".into()],codex_utils_path_uri::PathUri::parse(&format!("file://{}",home.path().display())).unwrap(),codex_protocol::protocol::ExecCommandSource::UnifiedExecStartup,&mut env).unwrap();
                for sequence in 0..8 {
                    let mut socket=std::os::unix::net::UnixStream::connect(&env[usage_capture::SOCKET_ENV]).unwrap();socket.set_read_timeout(Some(std::time::Duration::from_secs(30))).unwrap();
                    socket.write_all(b"USG2").unwrap();socket.write_all(env[usage_capture::TOKEN_ENV].as_bytes()).unwrap();socket.write_all(b"P").unwrap();socket.write_all(uuid::Uuid::new_v4().simple().to_string().as_bytes()).unwrap();socket.write_all(&4u64.to_be_bytes()).unwrap();socket.write_all(b"null").unwrap();
                    let mut response=String::new();socket.read_to_string(&mut response).unwrap();let ack:serde_json::Value=serde_json::from_str(&response).unwrap();assert_eq!(ack["sequence"],sequence,"{ack}");
                }
                assert_eq!(usage_capture::finish(thread,&call).unwrap().unwrap().0,vec![serde_json::Value::Null;8]);
                let recovered=usage_capture::pending(home.path(),thread).unwrap();usage_capture::clear_recovered(&recovered[0].0).unwrap();
            }
        }).unwrap());
    }
    let failures=workers.into_iter().map(|w|w.join().is_err()).collect::<Vec<_>>();assert!(!failures.into_iter().any(|v|v));
}
"""
