//! Native child used by batch_process.py. Exercise the real process handle
//! and inherited pipes, with no shell, shebang, or editor installation.
use std::{
    env, fs,
    io::{self, Write},
    process::{self, Command},
    thread::sleep,
    time::Duration,
};

fn main() {
    let mut args = env::args().skip(1);
    let first = args.next();
    if first.as_deref() == Some("--hold-pipes") {
        sleep(Duration::from_secs(3));
        return;
    }
    assert_eq!(first.as_deref(), Some("-b"));
    let args: Vec<_> = args.collect();
    let mode = fs::read_to_string("scenario").unwrap();
    let mode = mode.as_str();
    writeln!(
        fs::OpenOptions::new()
            .append(true)
            .create(true)
            .open("children")
            .unwrap(),
        "{}",
        process::id()
    )
    .unwrap();
    if !args.iter().any(|s| s == "--script") {
        match mode {
            "profile" => {
                let profile = env::var("ASEPRITE_USER_FOLDER").unwrap();
                assert_eq!(profile, env::var("ASEPRITE_USER_DIR").unwrap());
                println!("{profile}");
                return;
            }
            "cli_hang" => sleep(Duration::from_secs(15)),
            "cli_slow" => sleep(Duration::from_secs(1)),
            "cli_long" => sleep(Duration::from_millis(3400)),
            _ => {}
        }
        println!("cli");
        return;
    }
    let param = |prefix: &str| {
        args.iter()
            .find_map(|arg| arg.strip_prefix(prefix))
            .unwrap()
    };
    let request: serde_json::Value =
        serde_json::from_slice(&fs::read(param("request=")).unwrap()).unwrap();
    if let Some(stage) = request["args"]["_stage"]["file"].as_str() {
        fs::write(stage, b"replacement").unwrap();
    }
    let reply = param("response=");
    let part = format!("{reply}.part");
    let body = match mode {
        "bad_json" => "{",
        "lua_error" => r#"{"ok":false,"error":"script failed"}"#,
        _ => r#"{"ok":true,"result":42}"#,
    };
    fs::write(&part, body).unwrap();
    match mode {
        "missing" => return,
        "partial" => sleep(Duration::from_secs(15)),
        "overflow" => {
            io::stdout().write_all(&vec![b'x'; (4 << 20) + 1]).unwrap();
            io::stdout().flush().unwrap();
            sleep(Duration::from_secs(15));
        }
        "slow_write" => sleep(Duration::from_millis(
            env::var("SLOW_WRITE_MS").unwrap().parse().unwrap(),
        )),
        "flood" => {
            let data = vec![b'x'; 262144];
            io::stderr().write_all(&data).unwrap();
            io::stdout().write_all(&data).unwrap();
        }
        _ => {}
    }
    fs::rename(part, reply).unwrap();
    match mode {
        "hang" => {
            // Drop both output handles before exit to exercise EOF racing wait().
            #[cfg(unix)]
            unsafe {
                libc::close(1);
                libc::close(2);
            }
            #[cfg(windows)]
            unsafe {
                use std::os::windows::io::AsRawHandle;
                windows_sys::Win32::Foundation::CloseHandle(io::stdout().as_raw_handle());
                windows_sys::Win32::Foundation::CloseHandle(io::stderr().as_raw_handle());
            }
            sleep(Duration::from_secs(15));
        }
        "failed" => {
            eprintln!("exit failure");
            process::exit(7);
        }
        "pipe" => {
            // Intentionally orphan this short-lived helper so it retains the pipes.
            let mut helper = Command::new(env::current_exe().unwrap())
                .arg("--hold-pipes")
                .spawn()
                .unwrap();
            assert!(helper.try_wait().unwrap().is_none());
        }
        _ => {}
    }
}
