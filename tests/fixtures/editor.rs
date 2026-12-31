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
    if args
        .last()
        .is_some_and(|path| path.ends_with("session.lua"))
    {
        session(mode);
        return;
    }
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

fn session(mode: &str) {
    use serde_json::{Value, json};
    let mut pending = None;
    for line in io::stdin().lines() {
        let line = line.unwrap();
        let (seq, body) = line.split_once(' ').unwrap();
        let req: Value = serde_json::from_str(body).unwrap();
        let tool = req["tool"].as_str().unwrap();
        writeln!(
            fs::OpenOptions::new()
                .append(true)
                .create(true)
                .open("session-log")
                .unwrap(),
            "{tool}"
        )
        .unwrap();
        if pending.is_some() {
            assert_eq!(tool, "finish_save");
        }
        let reply = match tool {
            "ping" => json!({"ok":true,"result":{"ui":false,"mode":"session"}}),
            "open_sprite" => {
                match mode {
                    "session_timeout" => sleep(Duration::from_secs(12)),
                    "session_wrong_id" => println!("@ase-mcp 99 {{}}"),
                    "session_broken" => println!("@ase-mcp {seq} broken"),
                    "session_eof" => return,
                    _ => {}
                }
                json!({"ok":true,"result":{"id":3}})
            }
            "save_sprite" => {
                let stage = req["args"]["_stage"]["file"].as_str().unwrap();
                if mode == "session_conflict" {
                    fs::copy("canvas.aseprite", stage).unwrap();
                } else {
                    fs::write(stage, b"replacement").unwrap();
                }
                pending = Some(req["args"]["file"].as_str().unwrap().to_owned());
                fs::write("dispatched", b"").unwrap();
                while !std::path::Path::new("resume").exists() {
                    sleep(Duration::from_millis(5));
                }
                json!({"ok":true,"result":{},"pendingSave":stage})
            }
            "finish_save" => {
                assert!(req["args"]["abort"].is_null());
                let path = pending.take().unwrap();
                if mode == "session_conflict" && std::path::Path::new("external").exists() {
                    // Replace only after publication and before the editor acknowledges.
                    fs::rename("external", path).unwrap();
                }
                json!({"ok":true,"result":{"id":3}})
            }
            "get_sprite_info" => json!({"ok":true,"result":{"id":3}}),
            _ => panic!("unexpected {tool}"),
        };
        println!("ordinary diagnostic\n@ase-mcp {seq} {reply}");
        io::stdout().flush().unwrap();
    }
}
