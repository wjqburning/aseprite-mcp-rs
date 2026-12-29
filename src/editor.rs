use super::*;
use crate::bridge::Bridge;
use std::{
    env, fs,
    io::ErrorKind,
    os::unix::{fs::PermissionsExt, process::CommandExt},
    path::{Path, PathBuf},
    process::Stdio,
    time::Duration,
};
use tokio::{
    io::{AsyncRead, AsyncReadExt},
    process::Command,
    time::{sleep, timeout},
};
pub const RUNTIME: &str = include_str!("../lua/runtime.lua");
const EXTENSION: [(&str, &[u8]); 2] = [
    ("plugin.lua", include_bytes!("../extension/plugin.lua")),
    ("package.json", include_bytes!("../extension/package.json")),
];
const MISSING: &str = "Aseprite not found. Set ASEPRITE_PATH to its executable.";

fn setting(key: &str, def: u64, min: u64, max: u64) -> Result<u64> {
    let Some(v) = env::var_os(key) else {
        return Ok(def);
    };
    let n = v
        .to_string_lossy()
        .parse::<u64>()
        .with_context(|| format!("{key} must be in {min}..{max}"))?;
    ensure!((min..=max).contains(&n), "{key} must be in {min}..{max}");
    Ok(n)
}
fn executable(home: &Path) -> Option<PathBuf> {
    let mut candidates=match env::var_os("ASEPRITE_PATH").filter(|s|!s.is_empty()){
        Some(s)=>vec![PathBuf::from(s)],
        None=>vec![PathBuf::from("/Applications/Aseprite.app/Contents/MacOS/aseprite"),
            home.join("Applications/Aseprite.app/Contents/MacOS/aseprite"),
            home.join("Library/Application Support/Steam/steamapps/common/Aseprite/Aseprite.app/Contents/MacOS/aseprite"),
            PathBuf::from("aseprite")]
    };
    if candidates.last()?.components().count() == 1 {
        let name = candidates.pop()?;
        candidates.extend(
            env::split_paths(&env::var_os("PATH").unwrap_or_default())
                .filter(|p| p.is_absolute())
                .map(|p| p.join(&name)),
        );
    }
    candidates
        .into_iter()
        .find(|p| {
            p.is_file()
                && p.metadata()
                    .is_ok_and(|m| m.permissions().mode() & 0o111 != 0)
        })
        .and_then(|p| std::path::absolute(p).ok())
}

pub struct Editor {
    exe: Option<PathBuf>,
    work: PathBuf,
    extension: PathBuf,
    batch_timeout: Duration,
    live_timeout: Duration,
    live: Bridge,
}
impl Editor {
    pub async fn new() -> Result<Self> {
        let home = env::home_dir().context("no home directory")?;
        let mut work = env::current_dir()?;
        if let Some(path) = env::var_os("ASEPRITE_MCP_WORKDIR").filter(|p| !p.is_empty()) {
            work.push(path);
        }
        ensure!(work.is_dir(), "invalid work directory {}", work.display());
        let user = env::var_os("ASEPRITE_USER_DIR")
            .filter(|s| !s.is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                if cfg!(target_os = "macos") {
                    home.join("Library/Application Support/Aseprite")
                } else {
                    env::var_os("XDG_CONFIG_HOME")
                        .map(PathBuf::from)
                        .unwrap_or_else(|| home.join(".config"))
                        .join("aseprite")
                }
            });
        let extension = user.join("extensions/aseprite-mcp-bridge");
        Ok(Self {
            exe: executable(&home),
            work,
            batch_timeout: Duration::from_millis(setting(
                "ASEPRITE_MCP_BATCH_TIMEOUT_MS",
                120000,
                1,
                3600000,
            )?),
            live_timeout: Duration::from_millis(setting(
                "ASEPRITE_MCP_LIVE_TIMEOUT_MS",
                55000,
                1,
                3600000,
            )?),
            live: Bridge::new(
                setting("ASEPRITE_MCP_PORT", 41234, 0, 65535)? as u16,
                extension.clone(),
            )
            .await,
            extension,
        })
    }
    fn paths(&self, a: &mut Value) {
        for key in [
            "file",
            "out",
            "textureFilename",
            "dataFilename",
            "saveAs",
            "filename",
            "image",
            "sprite",
            "fromSprite",
        ] {
            if let Some(s) = a[key]
                .as_str()
                .filter(|s| !s.is_empty() && !Path::new(s).is_absolute())
            {
                if matches!(key, "sprite" | "fromSprite")
                    && !s.contains(['/', '\\'])
                    && Path::new(s).extension().is_none()
                {
                    continue;
                }
                a[key] = json!(self.work.join(s));
            }
        }
        for key in ["brush", "image", "palette"] {
            if a[key].is_object() {
                self.paths(&mut a[key]);
            }
        }
    }
    async fn open_documents(&self) -> Result<Value> {
        Ok(self
            .invoke("list_sprites", "live", &json!({"protect":true}), true)
            .await?["result"]
            .take())
    }

    // Create-only writers already reject existing files atomically. An open
    // tab can still own a path that was moved or deleted outside Aseprite.
    pub async fn check_new_outputs(&self, mode: &str, paths: &[&Path]) -> Result<()> {
        if mode == "live" || self.live.connected() {
            writes::Writes::check_new_outputs(&self.open_documents().await?, paths)?;
        }
        Ok(())
    }

    pub async fn call(&self, name: &str, mut a: Value, read_only: bool) -> Result<Reply> {
        match name {
            "api_docs" | "list_preferences" | "list_commands" => {
                return reference::lookup(name, &a);
            }
            "status" => {
                let batch = match self.invoke("ping", "batch", &json!({}), true).await {
                    Ok(mut r) => r["result"].take(),
                    Err(e) => json!(format!("{e:#}")),
                };
                return Ok(text(
                    json!({"executable":self.exe.as_deref().unwrap_or(Path::new("")),"batch":batch,"live":self.live.status(),"extensionInstalled":installed(&self.extension),"workDir":self.work}),
                ));
            }
            "install_extension" => {
                install(&self.extension)?;
                return Ok(text(json!({"installedTo":self.extension})));
            }
            "cli" => {
                let args: Vec<String> = serde_json::from_value(a["args"].take())?;
                return Ok(text(
                    self.command(&args, seconds(&a, "timeoutSeconds", self.batch_timeout)?)
                        .await?,
                ));
            }
            _ => {}
        }
        self.paths(&mut a);
        let backend = a
            .as_object_mut()
            .context("expected object")?
            .remove("backend");
        let requested = backend.as_ref().and_then(Value::as_str).unwrap_or("auto");
        let mode = if name == "ask_user"
            || requested == "live"
            || (requested == "auto" && self.live.connected())
        {
            "live"
        } else {
            "batch"
        };
        match name {
            "launch_aseprite" => return self.launch(&a).await,
            "export" if a["filenameFormat"].is_string() => {
                let file = Path::new(a["file"].as_str().context("missing output path")?);
                let format = a["filenameFormat"]
                    .as_str()
                    .context("missing filename format")?
                    .replace(
                        "{path}",
                        &file
                            .parent()
                            .context("missing output directory")?
                            .to_string_lossy(),
                    )
                    .replace(
                        "{title}",
                        &file
                            .file_stem()
                            .context("missing output stem")?
                            .to_string_lossy(),
                    )
                    .replace(
                        "{extension}",
                        &file
                            .extension()
                            .context("missing output extension")?
                            .to_string_lossy(),
                    );
                let template = self.work.join(format);
                ensure!(
                    !template
                        .parent()
                        .context("invalid filename format")?
                        .to_string_lossy()
                        .contains('{'),
                    "use a fixed output directory and put frame placeholders in the filename"
                );
                a["filenameFormat"] = json!(template);
            }
            "batch_operations" => {
                for op in a["operations"]
                    .as_array_mut()
                    .context("missing operations")?
                {
                    self.paths(&mut op["args"]);
                }
            }
            "snapshot" => return self.snapshot(mode, a).await,
            "export_unreal" => return self.export_unreal(mode, &a).await,
            "compose_preview" => {
                for item in a["items"].as_array_mut().context("missing items")? {
                    self.paths(item)
                }
                return self.preview(name, mode, a).await;
            }
            "compare_frames" | "preview_animation" | "analyze_sprite" | "validate_animation"
            | "extract_palette" => return self.inspect(name, mode, &a).await,
            "render_preview" => return self.preview("render", mode, a).await,
            "clipboard" if a["action"] == "get_image" => {
                if a["file"].is_null() {
                    return self.preview(name, mode, a).await;
                }
                a["out"] = a["file"].clone();
            }
            _ => {}
        }
        let closing = name == "close_sprite" && a["save"] == true;
        if closing || (name == "save_sprite" && a["file"].is_null()) {
            ensure!(a["copy"] != true, "file is required when copy=true");
            let info = self.invoke("get_sprite_info", mode, &a, false).await?;
            let info = &info["result"];
            ensure!(
                info["hasFile"] == true,
                "Sprite has never been saved; pass 'file' to save_sprite"
            );
            let sprite = if mode == "live" {
                &info["id"]
            } else {
                &info["filename"]
            };
            a = json!({"sprite":sprite,"file":info["filename"]});
        }
        let handler = if closing { "save_sprite" } else { name };
        let mut writes = writes::Writes::begin(handler, &mut a, mode == "live", read_only)?;
        let check_tabs = writes.has_outputs() || a["filename"].is_string();
        if check_tabs && (mode == "live" || self.live.connected()) {
            writes.protect_open(handler, &a, &self.open_documents().await?)?;
        }
        // Export changes files but must treat the source canvas as read-only.
        let temporary_inputs = read_only
            || matches!(handler, "export" | "export_sprite_sheet" | "save_palette")
            || (handler == "select" && a["action"] == "save")
            || (handler == "save_sprite" && a["copy"] == true);
        let mut reply = self.invoke(handler, mode, &a, temporary_inputs).await?;
        // The editor may have connected or opened the target while batch rendered.
        if mode == "batch" && check_tabs && self.live.connected() {
            writes.protect_open(handler, &a, &self.open_documents().await?)?;
        }
        let token = reply.as_object_mut().and_then(|o| o.remove("pendingSave"));
        let mut saved = match writes.verify(handler, reply) {
            Ok(saved) => saved,
            Err(err) => {
                if let Some(token) = token {
                    let abort = json!({"token":token, "abort":true});
                    if let Err(cleanup) = self.invoke("finish_save", mode, &abort, false).await {
                        return Err(err.context(format!("Could not cancel live save: {cleanup}")));
                    }
                }
                return Err(err);
            }
        };
        if let Some(token) = token {
            // Only acknowledge the live save after publication. Never save back
            // through a staging file that may now be linked to a published file.
            let dir = tempfile::tempdir().context("Files written, cannot finalize live tab")?;
            let request =
                json!({"token":token,"dir":dir.path(),"revision":writes.published_revision()?});
            let mut reply = self
                .invoke("finish_save", mode, &request, false)
                .await
                .context("Files written but live tab could not be marked saved")?;
            let summary = reply["result"].take();
            if handler == "save_sprite" {
                saved["result"]["sprite"] = summary;
            } else {
                saved["result"]
                    .as_object_mut()
                    .context("missing sprite info")?
                    .extend(summary.as_object().context("missing saved sprite")?.clone());
            }
        }
        if closing {
            // Re-check isModified in Lua, even if a caller also sent discardChanges.
            return Ok(present(
                self.invoke("close_sprite", mode, &json!({"sprite":a["sprite"]}), false)
                    .await?,
            ));
        }
        Ok(present(saved))
    }
    pub async fn invoke(
        &self,
        name: &str,
        mode: &str,
        args: &Value,
        read_only: bool,
    ) -> Result<Value> {
        let mut request = json!({"tool":name,"args":args,"readOnly":read_only});
        if mode == "live" {
            let source = if name == "open_sprite" {
                &args["file"]
            } else {
                &args["sprite"]
            };
            for input in [source, &args["fromSprite"]] {
                if let Some(file) = input.as_str().filter(|s| Path::new(s).is_absolute())
                    && let Some(revision) = writes::input_revision(Path::new(file))
                {
                    request["inputs"][file] = json!({"file":file,"revision":revision});
                }
            }
            let limit = if name == "ask_user" {
                seconds(args, "timeoutSeconds", Duration::from_secs(300))?
                    .checked_add(Duration::from_secs(15))
                    .context("timeout too large")?
            } else {
                self.live_timeout
            };
            return self
                .live
                .call(serde_json::to_string(&request)?, limit)
                .await;
        }
        let tmp = tempfile::tempdir()?;
        let d = tmp.path();
        fs::write(d.join("runtime.lua"), RUNTIME)?;
        fs::write(d.join("runner.lua"), include_bytes!("../lua/runner.lua"))?;
        fs::write(d.join("request.json"), serde_json::to_vec(&request)?)?;
        let mut params = Vec::new();
        for (key, file) in [
            ("runtime", "runtime.lua"),
            ("request", "request.json"),
            ("response", "response.json"),
        ] {
            params.extend([
                "--script-param".into(),
                format!("{key}={}", d.join(file).display()),
            ]);
        }
        params.extend([
            "--script".into(),
            d.join("runner.lua").to_string_lossy().into_owned(),
        ]);
        let logs = self.command(&params, self.batch_timeout).await?;
        decode(
            &fs::read(d.join("response.json"))
                .with_context(|| format!("missing response from Aseprite: {logs}"))?,
        )
    }
    async fn command(&self, args: &[String], limit: Duration) -> Result<Value> {
        let mut child = Command::new(self.exe.as_ref().context(MISSING)?)
            .current_dir(&self.work)
            .arg("-b")
            .args(args)
            .kill_on_drop(true)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()?;
        let stdout = child.stdout.take().context("missing stdout")?;
        let stderr = child.stderr.take().context("missing stderr")?;
        let (status, out, err) = timeout(limit, async {
            tokio::try_join!(child.wait(), capture(stdout), capture(stderr))
        })
        .await
        .context("Aseprite batch timed out")??;
        ensure!(status.success(), "Aseprite {status}: {err} {out}");
        Ok(json!({"exitCode":0,"stdout":out.trim(),"stderr":err.trim()}))
    }
    async fn launch(&self, a: &Value) -> Result<Reply> {
        if self.live.connected() {
            if a["file"].is_null() {
                return Ok(text(
                    json!({"alreadyConnected":true,"live":self.live.status()}),
                ));
            }
            return Ok(present(
                self.invoke("open_sprite", "live", &json!({"file":a["file"]}), false)
                    .await?,
            ));
        }
        ensure!(
            self.live.status()["listening"] == true,
            "live bridge unavailable: {}",
            self.live.status()
        );
        let exe = self.exe.as_ref().context(MISSING)?;
        install(&self.extension)?;
        let mut cmd = Command::new(exe);
        cmd.current_dir(&self.work)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if let Some(file) = a["file"].as_str() {
            cmd.arg(file);
        }
        // SAFETY: setsid is async-signal-safe and separates the GUI from the MCP process group.
        unsafe {
            cmd.as_std_mut().pre_exec(|| {
                if libc::setsid() < 0 {
                    Err(std::io::Error::last_os_error())
                } else {
                    Ok(())
                }
            });
        }
        let mut child = cmd.spawn()?;
        let wait = seconds(a, "waitSeconds", Duration::from_secs(30))?;
        let ready = timeout(wait, async {
            while !self.live.connected() {
                if let Some(status) = child.try_wait()? {
                    anyhow::bail!("Aseprite exited: {status}")
                }
                sleep(Duration::from_millis(100)).await;
            }
            Ok::<_, anyhow::Error>(())
        })
        .await;
        let mut v =
            json!({"launched":exe,"connected":self.live.connected(),"live":self.live.status()});
        match ready {
            Ok(result) => result?,
            Err(_) => {
                v["hint"] = json!("Check the extension port and review any permission prompts.")
            }
        }
        Ok(text(v))
    }
}
fn seconds(a: &Value, key: &str, default: Duration) -> Result<Duration> {
    match a[key].as_f64() {
        Some(s) => Ok(Duration::try_from_secs_f64(s)?),
        None => Ok(default),
    }
}
async fn capture(stream: impl AsyncRead + Unpin) -> std::io::Result<String> {
    let mut bytes = Vec::new();
    stream.take((4 << 20) + 1).read_to_end(&mut bytes).await?;
    if bytes.len() > 4 << 20 {
        return Err(std::io::Error::other("editor output exceeded 4 MiB"));
    }
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}
fn installed(dir: &Path) -> bool {
    EXTENSION
        .iter()
        .all(|(file, body)| fs::read(dir.join(file)).is_ok_and(|data| data == *body))
}
fn install(dir: &Path) -> Result<()> {
    if installed(dir) {
        return Ok(());
    }
    match dir.symlink_metadata() {
        Ok(_) => anyhow::bail!(
            "refusing to overwrite existing extension in {}",
            dir.display()
        ),
        Err(e) if e.kind() != ErrorKind::NotFound => return Err(e.into()),
        _ => {}
    }
    let parent = dir.parent().context("invalid extension path")?;
    fs::create_dir_all(parent)?;
    let stage = tempfile::tempdir_in(parent)?;
    for (file, body) in EXTENSION {
        let path = stage.path().join(file);
        fs::write(&path, body)?;
        fs::set_permissions(path, fs::Permissions::from_mode(0o600))?;
    }
    fs::rename(stage.path(), dir)?;
    Ok(())
}

#[test]
fn protects_extension() {
    let root = tempfile::tempdir().unwrap();
    let dir = root.path().join("bridge");
    install(&dir).unwrap();
    install(&dir).unwrap();
    fs::write(dir.join("plugin.lua"), "edited").unwrap();
    assert!(install(&dir).is_err());
}

#[tokio::test]
#[ignore = "requires installed Aseprite"]
async fn preview_compositing() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let mut editor = Editor::new().await?;
    editor.work = dir.path().to_owned();
    let file = "test.aseprite";
    let catalog = Catalog::new()?;
    let run = async |name: &str, a: Value| -> Result<Value> {
        let (handler, args) = catalog.resolve(name, a)?;
        let read_only = catalog.read_only(name, &args);
        Ok(
            serde_json::to_value(editor.call(&handler, args, read_only).await?)?["content"][0]
                .take(),
        )
    };
    run(
        "create_sprite",
        json!({"backend":"batch","operation":{"kind":"blank","file":file,"width":12,"height":12,"layerName":"base"}}),
    )
    .await?;
    run("configure_editor",json!({"backend":"batch","sprite":file,"operation":{"kind":"active","layer":"base","brush":{"size":1,"center":{"x":0,"y":0}}}})).await?;
    run(
        "draw",
        json!({"backend":"batch","sprite":file,"operation":{"kind":"pixels","pixels":[
        {"x":1,"y":2,"color":"#ff0044"},{"x":3,"y":4,"color":"#00ff00"}]}}),
    )
    .await?;
    let decode_png = |value: Value| -> Result<image::RgbaImage> {
        let data = STANDARD.decode(value["data"].as_str().context("missing PNG")?)?;
        Ok(image::load_from_memory_with_format(&data, image::ImageFormat::Png)?.into_rgba8())
    };
    let preview = decode_png(
        run(
            "preview",
            json!({"sprite":file,"operation":{"kind":"png","maxSize":120}}),
        )
        .await?,
    )?;
    assert_eq!(preview.dimensions(), (120, 120));
    let scene = decode_png(
        run(
            "preview_scene",
            json!({
                "backend":"batch","width":64,"height":16,"maxSize":64,"background":"#222222",
                "items":[{"sprite":file,"x":0,"y":0},{"sprite":file,"x":2,"y":2},
                         {"sprite":file,"x":16,"y":0,"opacity":0}]
            }),
        )
        .await?,
    )?;
    assert_eq!(scene.get_pixel(1, 2).0, [255, 0, 68, 255]);
    assert_eq!(scene.get_pixel(3, 4).0, [255, 0, 68, 255]);
    assert_eq!(scene.get_pixel(17, 2).0, [34, 34, 34, 255]);
    Ok(())
}
