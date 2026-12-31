use super::*;
use crate::bridge::Bridge;
#[cfg(unix)]
use std::os::unix::{fs::PermissionsExt, process::CommandExt};
use std::{
    env, fs,
    io::ErrorKind,
    path::{Path, PathBuf},
    process::Stdio,
    time::Duration,
};
use tokio::{
    io::{AsyncRead, AsyncReadExt},
    process::{Child, Command},
    time::{Instant, sleep, sleep_until, timeout},
};
pub const RUNTIME: &str = include_str!(concat!(env!("OUT_DIR"), "/runtime.lua"));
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
    let mut candidates = match env::var_os("ASEPRITE_PATH").filter(|s| !s.is_empty()) {
        Some(s) => vec![PathBuf::from(s)],
        #[cfg(windows)]
        None => windows::candidates(home),
        #[cfg(unix)]
        None => vec![
            PathBuf::from("/Applications/Aseprite.app/Contents/MacOS/aseprite"),
            home.join("Applications/Aseprite.app/Contents/MacOS/aseprite"),
            home.join("Library/Application Support/Steam/steamapps/common/Aseprite")
                .join("Aseprite.app/Contents/MacOS/aseprite"),
            PathBuf::from("aseprite"),
        ],
    };
    if candidates.last()?.components().count() == 1 {
        let name = candidates.pop()?;
        candidates.extend(
            env::split_paths(&env::var_os("PATH").unwrap_or_default())
                .filter(|p| p.is_absolute())
                .map(|p| p.join(&name)),
        );
    }
    #[cfg(windows)]
    for p in &mut candidates {
        if p.extension().is_none() {
            p.set_extension("exe");
        }
    }
    candidates
        .into_iter()
        .find(|p| {
            #[cfg(unix)]
            let executable = p
                .metadata()
                .is_ok_and(|m| m.permissions().mode() & 0o111 != 0);
            #[cfg(windows)]
            let executable = p
                .extension()
                .is_some_and(|ext| ext.eq_ignore_ascii_case("exe"));
            p.is_file() && executable
        })
        .and_then(|p| std::path::absolute(p).ok())
}

#[derive(serde::Deserialize)]
struct Timeouts {
    batch_ms: u64,
    simple_cli_ms: u64,
    simple_cli_args: Vec<Vec<String>>,
    live_ms: u64,
    exit_ms: u64,
}

impl Timeouts {
    fn cli_default(&self, args: &[String]) -> Duration {
        // Match the entire argument list. Extra flags or files may trigger real work.
        let ms = if self.simple_cli_args.iter().any(|cmd| cmd == args) {
            self.batch_ms.min(self.simple_cli_ms)
        } else {
            self.batch_ms
        };
        Duration::from_millis(ms)
    }
}

pub struct Editor {
    exe: Option<PathBuf>,
    work: PathBuf,
    extension: PathBuf,
    timeouts: Timeouts,
    live: Bridge,
    pub previews: frames::PreviewCache,
    pub session: Mutex<session::Session>,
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
                if cfg!(windows) {
                    env::var_os("APPDATA")
                        .filter(|s| !s.is_empty())
                        .map(PathBuf::from)
                        .unwrap_or_else(|| home.join("AppData/Roaming"))
                        .join("Aseprite")
                } else if cfg!(target_os = "macos") {
                    home.join("Library/Application Support/Aseprite")
                } else {
                    env::var_os("XDG_CONFIG_HOME")
                        .map(PathBuf::from)
                        .unwrap_or_else(|| home.join(".config"))
                        .join("aseprite")
                }
            });
        let user = std::path::absolute(user)?;
        let extension = user.join("extensions/aseprite-mcp-bridge");
        let mut timeouts: Timeouts = serde_json::from_str(include_str!("../data/timeouts.json"))?;
        timeouts.batch_ms = setting(
            "ASEPRITE_MCP_BATCH_TIMEOUT_MS",
            timeouts.batch_ms,
            1,
            3600000,
        )?;
        timeouts.live_ms = setting("ASEPRITE_MCP_LIVE_TIMEOUT_MS", timeouts.live_ms, 1, 3600000)?;
        Ok(Self {
            exe: executable(&home),
            previews: frames::PreviewCache::default(),
            work,
            session: Mutex::new(session::Session::new(
                &user,
                timeouts.batch_ms,
                timeouts.exit_ms,
            )),
            timeouts,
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
            "reference",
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
    pub(crate) async fn open_documents(&self) -> Result<Value> {
        Ok(self
            .invoke("list_sprites", "live", &json!({"protect":true}), true)
            .await?["result"]
            .take())
    }

    // Create-only writers already reject existing files atomically. An open
    // tab can still own a path that was moved or deleted outside Aseprite.
    pub async fn check_new_outputs(&self, mode: &str, paths: &[&Path]) -> Result<()> {
        {
            let session = self.session.lock().await;
            for path in paths {
                writes::outside_recovery(path, &session.recovery)?;
            }
            writes::Writes::check_new_outputs(&session.tabs(), paths)?;
        }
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
                    json!({"session":self.session.lock().await.status()?,"executable":self.exe.as_deref().unwrap_or(Path::new("")),"batch":batch,"live":self.live.status(),"extensionInstalled":installed(&self.extension),"workDir":self.work}),
                ));
            }
            "install_extension" => {
                install(&self.extension)?;
                return Ok(text(json!({"installedTo":self.extension})));
            }
            "cli" => {
                let args: Vec<String> = serde_json::from_value(a["args"].take())?;
                let limit = seconds(&a, "timeoutSeconds", self.timeouts.cli_default(&args))?;
                return Ok(text(self.command(&args, limit, None).await?));
            }
            _ => {}
        }
        let backend = a
            .as_object_mut()
            .context("expected object")?
            .remove("backend");
        let requested = backend.as_ref().and_then(Value::as_str).unwrap_or("auto");
        let mode = match requested {
            "session" => "session",
            "auto" if name == "ask_user" || self.live.connected() => "live",
            "auto" | "batch" => "batch",
            "live" => "live",
            _ => anyhow::bail!("unknown backend"),
        };
        if a.get("expectedRevision").is_some() || a.get("expectedContext").is_some() {
            ensure!(
                mode == "live" && a["sprite"].is_u64() && a["expectedRevision"].is_string(),
                "Live guard requires live backend, numeric sprite ID and expectedRevision"
            );
        }
        let increment = self.previews.request(mode, &a)?;
        // Export writes to disk, but does not mutate the reviewed canvas.
        let canvas_read_only = read_only
            || matches!(
                name,
                "export"
                    | "export_sprite_sheet"
                    | "save_palette"
                    | "save_style"
                    | "correct_style"
                    | "export_pack"
                    | "preview_animation"
                    | "export_unreal"
                    | "snapshot"
            )
            || (name == "select" && a["action"] == "save")
            || (name == "save_sprite" && a["copy"] == true);
        let draft_save = if mode == "session" {
            self.session
                .lock()
                .await
                .prepare(name, &mut a, canvas_read_only)?
        } else {
            ensure!(a["reviewId"].is_null(), "reviewId requires backend=session");
            ensure!(a["draft"] != true, "draft requires backend=session");
            ensure!(
                !session::is_handle(&a["sprite"]),
                "session handle requires backend=session"
            );
            None
        };
        self.paths(&mut a);
        let result = self
            .dispatch(name, mode, a, canvas_read_only, increment, draft_save)
            .await;
        if mode == "session" && session::opening(name) && result.is_err() {
            // prepare already rejected any occupied session. An error here
            // can only leave a partially initialized new document.
            self.session.lock().await.shutdown().await?;
        }
        result
    }

    async fn dispatch(
        &self,
        name: &str,
        mode: &str,
        mut a: Value,
        read_only: bool,
        increment: Option<frames::Increment<'_>>,
        draft_save: Option<session::DraftSave>,
    ) -> Result<Reply> {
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
            "export_pack" => {
                if let Some(files) = a["additionalFiles"].as_array_mut() {
                    for file in files {
                        *file = json!(self.work.join(file.as_str().context("invalid asset path")?));
                    }
                }
                return self.export_pack(mode, &a).await;
            }
            "preview_directions" | "preview_patch" => {
                return self.preview(name, mode, a, None).await;
            }
            "save_style" => return style::save(self, mode, &a).await,
            "snapshot" => return self.snapshot(mode, a).await,
            "export_unreal" => return self.export_unreal(mode, &a).await,
            "compose_preview" => {
                for item in a["items"].as_array_mut().context("missing items")? {
                    self.paths(item)
                }
                return self.preview(name, mode, a, None).await;
            }
            "check_style" | "derive_style" | "compare_style" | "preview_style"
            | "correct_style" | "compare_frames" | "preview_animation" | "analyze_sprite"
            | "validate_animation" | "extract_palette" => {
                return self.inspect(name, mode, &a).await;
            }
            "render_preview" => return self.preview("render", mode, a, increment).await,
            "clipboard" if a["action"] == "get_image" => {
                if a["file"].is_null() {
                    return self.preview(name, mode, a, None).await;
                }
                a["out"] = a["file"].clone();
            }
            _ => {}
        }
        let mut source = None;
        if a["draft"] == true {
            let file = Path::new(a["file"].as_str().context("missing draft file")?);
            ensure!(output::native(file), "draft requires .ase or .aseprite");
            output::check_native(file)?;
        }
        let closing = name == "close_sprite" && a["save"] == true;
        if closing || (name == "save_sprite" && a["file"].is_null()) {
            ensure!(a["copy"] != true, "file is required when copy=true");
            let info = self.invoke("get_sprite_info", mode, &a, false).await?;
            let info = &info["result"];
            ensure!(
                info["saveConflict"] != true,
                "Save conflict. Save to a new native file"
            );
            ensure!(
                info["hasFile"] == true,
                "Sprite has never been saved; pass 'file' to save_sprite"
            );
            let sprite = if mode != "batch" {
                &info["id"]
            } else {
                &info["filename"]
            };
            let mut save = json!({"sprite":sprite,"file":info["filename"]});
            for field in ["expectedRevision", "expectedContext"] {
                if let Some(v) = a.get(field) {
                    save[field] = v.clone();
                }
            }
            a = save;
        }
        let handler = if closing { "save_sprite" } else { name };
        let mut writes = writes::Writes::begin(handler, &mut a, mode != "batch", read_only)?;
        let check_tabs = writes.has_outputs() || a["filename"].is_string();
        if check_tabs {
            let tabs = {
                let session = self.session.lock().await;
                writes.protect_recovery(&session.recovery, &a)?;
                session.tabs()
            };
            if mode == "session" && draft_save != Some(session::DraftSave::SaveAs) {
                writes.protect_open(handler, &a, &tabs)?;
            } else {
                writes.protect_other(&a, &tabs)?;
            }
            if mode == "live" {
                writes.protect_open(handler, &a, &self.open_documents().await?)?;
            } else {
                self.protect_live_outputs(&mut writes, &a, draft_save)
                    .await?;
            }
        }
        let feedback = frames::Feedback::prepare(&mut a, increment)?;
        self.prepare_asset_edit(handler, mode, &mut a).await?;
        let mut reply = self.invoke(handler, mode, &a, read_only).await?;
        if mode == "session" && name == "open_sprite" {
            source = serde_json::from_value(reply["openedSource"].take())?;
        }
        let token = reply.get("pendingSave").cloned();
        let destination = if handler == "import_sprite_sheet" {
            "saveAs"
        } else {
            "file"
        };
        // Never query the worker holding a pending save. A GUI tab may
        // have appeared while the headless process rendered.
        let mut conflict = None;
        let verified = async {
            if mode == "session"
                && ((handler == "save_sprite" && a["copy"] != true)
                    || (handler == "new_sprite" && a["file"].is_string()))
            {
                ensure!(token.is_some(), "missing session save confirmation token");
            }
            if mode != "live" && check_tabs {
                self.protect_live_outputs(&mut writes, &a, draft_save)
                    .await?;
            }
            // Allocate everything needed to finish before publishing any bytes.
            let pending = token
                .as_ref()
                .map(|_| -> Result<_> {
                    Ok((
                        tempfile::tempdir()?,
                        Path::new(a[destination].as_str().context("missing saved path")?),
                    ))
                })
                .transpose()?;
            let (saved, staged) = writes.verify(handler, reply)?;
            let confirmation = if let Some((dir, file)) = pending {
                let staged = staged.context("missing staged revision")?;
                let revision = match writes.published_revision(&staged) {
                    Ok(revision) => revision,
                    Err(err) => {
                        if mode == "session" {
                            self.session.lock().await.mark_save_conflict(
                                file,
                                staged.revision(),
                                false,
                            );
                        } else {
                            conflict = Some(writes::Source::published(file, staged.revision()));
                        }
                        return Err(err);
                    }
                };
                Some((dir, file, revision))
            } else {
                None
            };
            Ok::<_, anyhow::Error>((saved, confirmation))
        }
        .await;
        let (mut saved, confirmation) = match verified {
            Ok(saved) => saved,
            Err(err) => {
                if let Some(token) = token {
                    let abort = json!({"token":token, "abort":true, "conflict":conflict,
                        "observed":conflict.as_ref().and_then(|s|writes::Source::read(&s.file))});
                    if let Err(cleanup) = self.invoke("finish_save", mode, &abort, false).await {
                        return Err(err.context(format!("Could not cancel {mode} save: {cleanup}")));
                    }
                }
                return Err(err);
            }
        };
        if let Some((dir, file, revision)) = confirmation {
            // Only acknowledge the document save after publication. Never save back
            // through a staging file that may now be linked to a published file.
            let published = writes::Source::published(file, revision.clone());
            let request = json!({"token":token,"dir":dir.path(),"source":published});
            let result = self.invoke("finish_save", mode, &request, false).await;
            let observed = writes::Source::read(file);
            if result.is_err() || observed.as_ref() != Some(&published) {
                if mode == "session" {
                    self.session
                        .lock()
                        .await
                        .mark_save_conflict(file, revision, result.is_ok());
                } else if let Ok(reply) = &result {
                    let notice =
                        json!({"token":token,"sprite":reply["result"]["id"],"observed":observed});
                    self.invoke("confirm_save",mode,&notice,false).await
                        .context("File changed on disk during save confirmation. Live conflict remains pending")?;
                }
                result.context("Files written but document could not be marked saved")?;
                anyhow::bail!(
                    "File changed on disk during save confirmation. Save to a new file: {}",
                    file.display()
                );
            }
            let mut reply = result?;
            if mode == "live" {
                // The editor keeps a provisional conflict across bridge disconnects
                // until the final disk check above has succeeded.
                let ack = json!({"token":token,"sprite":reply["result"]["id"],"confirmed":true});
                reply = self
                    .invoke("confirm_save", mode, &ack, false)
                    .await
                    .context("File written. Check Live document status before retrying")?;
            }
            source = Some(published);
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
            saved = self
                .invoke("close_sprite", mode, &json!({"sprite":a["sprite"]}), false)
                .await?;
        }
        if mode == "session" {
            let unchanged =
                saved.as_object_mut().and_then(|r| r.remove("noChange")) == Some(json!(true));
            self.session
                .lock()
                .await
                .complete(name, &a, read_only || unchanged, &mut saved, source)
                .await?;
        }
        Ok(match feedback {
            Some(feedback) => feedback.finish(saved),
            None => present(saved),
        })
    }

    // A reviewed write must check the GUI both before rendering and before
    // publication. A disconnected configured bridge cannot prove a tab is closed.
    async fn protect_live_outputs(
        &self,
        writes: &mut writes::Writes,
        args: &Value,
        draft_save: Option<session::DraftSave>,
    ) -> Result<()> {
        if self.live.connected() {
            writes.protect_other(args, &self.open_documents().await?)?;
        } else if draft_save == Some(session::DraftSave::WriteBack) {
            ensure!(
                self.live.status()["port"] == 0,
                "Live disconnected. Reconnect to check open tabs or save to a new file"
            );
        }
        Ok(())
    }

    pub async fn invoke(
        &self,
        name: &str,
        mode: &str,
        args: &Value,
        read_only: bool,
    ) -> Result<Value> {
        let mut request = json!({"tool":name,"args":args,"readOnly":read_only});
        if mode != "batch" {
            let source = if name == "open_sprite" {
                &args["file"]
            } else {
                &args["sprite"]
            };
            for input in [source, &args["fromSprite"]] {
                if let Some(file) = input.as_str().filter(|s| Path::new(s).is_absolute())
                    && let Some(origin) = writes::Source::read(Path::new(file))
                {
                    request["inputs"][file] = json!(origin);
                }
            }
            if mode == "session" {
                let mut session = self.session.lock().await;
                if session::opening(name) {
                    session
                        .start(self.exe.as_deref().context(MISSING)?, &self.work)
                        .await?;
                }
                let mut reply = session.request(&request).await?;
                if name == "open_sprite" {
                    // Bind the path guard to the exact revision sent to Lua.
                    let file = source.as_str().context("missing session file")?;
                    reply["openedSource"] = request["inputs"][file].clone();
                }
                return Ok(reply);
            }
            let limit = if name == "ask_user" {
                let seconds = args["timeoutSeconds"]
                    .as_f64()
                    .context("missing dialog timeout")?;
                Duration::try_from_secs_f64(seconds)?
                    .checked_add(Duration::from_secs(15))
                    .context("timeout too large")?
            } else {
                Duration::from_millis(self.timeouts.live_ms)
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
        let response = d.join("response.json");
        let logs = self
            .command(
                &params,
                Duration::from_millis(self.timeouts.batch_ms),
                Some(&response),
            )
            .await?;
        decode(
            &fs::read(response)
                .with_context(|| format!("missing response from Aseprite: {logs}"))?,
        )
    }
    async fn command(
        &self,
        args: &[String],
        limit: Duration,
        response: Option<&Path>,
    ) -> Result<Value> {
        let mut command = Command::new(self.exe.as_ref().context(MISSING)?);
        #[cfg(windows)]
        command.creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW);
        let mut child = command
            .current_dir(&self.work)
            .arg("-b")
            .args(args)
            .kill_on_drop(true)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()?;
        let result = monitor_batch(
            &mut child,
            response,
            limit,
            Duration::from_millis(self.timeouts.exit_ms),
        )
        .await;
        if let Err(error) = &result
            && child.try_wait()?.is_none()
        {
            // Reap this invocation before the caller drops its staging directory.
            child
                .kill()
                .await
                .with_context(|| format!("{error:#}; failed to reap Aseprite"))?;
        }
        result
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
        #[cfg(windows)]
        cmd.creation_flags(windows_sys::Win32::System::Threading::CREATE_NEW_PROCESS_GROUP);
        #[cfg(unix)]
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
async fn monitor_batch(
    child: &mut Child,
    response: Option<&Path>,
    limit: Duration,
    exit_timeout: Duration,
) -> Result<Value> {
    let started = Instant::now();
    let mut deadline = started + limit;
    let stdout = child.stdout.take().context("missing stdout")?;
    let stderr = child.stderr.take().context("missing stderr")?;
    let pipes = async { tokio::try_join!(capture(stdout), capture(stderr)) };
    tokio::pin!(pipes);
    let mut output = None;
    let mut status = None;
    let mut published = false;
    // Pipe EOF can precede exit, or lag it if another process inherited a pipe.
    // Only the managed Lua runner publishes a reply. Raw CLI calls have no such signal.
    loop {
        tokio::select! {
            biased;
            exit = child.wait(), if status.is_none() => {
                status = Some(exit?);
                deadline = deadline.min(Instant::now() + exit_timeout);
            }
            captured = &mut pipes, if output.is_none() => output = Some(captured?),
            _ = sleep_until(deadline) => {
                let phase = if status.is_some() {
                    "draining output after process exit"
                } else if published {
                    "waiting for process exit after script completion"
                } else if response.is_some() {
                    "waiting for script completion"
                } else {
                    "running CLI"
                };
                anyhow::bail!("Aseprite batch timed out {phase} ({} ms elapsed); check outputs before retrying", started.elapsed().as_millis());
            }
            _ = sleep(Duration::from_millis(25)), if response.is_some() && !published && status.is_none() => {
                if let Some(file) = response && file.try_exists()? {
                    published = true;
                    deadline = deadline.min(Instant::now() + exit_timeout);
                }
            }
        }
        if let (Some(status), Some((out, err))) = (status, &output) {
            ensure!(status.success(), "Aseprite {status}: {err} {out}");
            return Ok(json!({"exitCode":0,"stdout":out.trim(),"stderr":err.trim()}));
        }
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
        #[cfg(windows)]
        windows::check_directory(dir)?;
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
    #[cfg(windows)]
    windows::make_private(stage.path())?;
    for (file, body) in EXTENSION {
        let path = stage.path().join(file);
        fs::write(&path, body)?;
        #[cfg(unix)]
        fs::set_permissions(path, fs::Permissions::from_mode(0o600))?;
    }
    fs::rename(stage.path(), dir)?;
    #[cfg(windows)]
    windows::check_directory(dir)?;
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
