// A worker belongs to one MCP connection. Only the editor's serialized
// dispatch path can drive it, including the entire save handshake.
use super::*;
use std::{
    fs,
    path::{Path, PathBuf},
    process::Stdio,
    time::Duration,
};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    process::{Child, ChildStdout, Command},
    time::{Instant, timeout},
};

const PREFIX: &str = "ase-session-";
pub fn is_handle(value: &Value) -> bool {
    value
        .as_str()
        .and_then(|s| s.strip_prefix(PREFIX))
        .is_some_and(|id| id.len() == 32 && id.bytes().all(|b| b.is_ascii_hexdigit()))
}

const MAX_FRAME: u64 = 32 << 20;
const IDLE: Duration = Duration::from_secs(300);

struct Worker {
    child: Child,
    stdout: BufReader<ChildStdout>,
    seq: u64,
    last: Instant,
    _dir: tempfile::TempDir,
}

impl Worker {
    fn start(exe: &Path, work: &Path) -> Result<Self> {
        let dir = tempfile::tempdir()?;
        let runtime = dir.path().join("runtime.lua");
        let script = dir.path().join("session.lua");
        let profile = dir.path().join("profile");
        fs::create_dir(&profile)?;
        fs::write(&runtime, editor::RUNTIME)?;
        fs::write(&script, include_bytes!("../lua/session.lua"))?;
        let mut cmd = Command::new(exe);
        #[cfg(windows)]
        cmd.creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW);
        let mut child = cmd
            .current_dir(work)
            .env("ASEPRITE_USER_FOLDER", &profile)
            .env("ASEPRITE_USER_DIR", &profile)
            .args(["-b", "--script-param"])
            .arg(format!("runtime={}", runtime.display()))
            .arg("--script-param")
            .arg(format!("maxFrame={MAX_FRAME}"))
            .arg("--script")
            .arg(script)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .kill_on_drop(true)
            .spawn()?;
        let stdout = BufReader::new(child.stdout.take().context("missing session stdout")?);
        Ok(Self {
            child,
            stdout,
            seq: 0,
            last: Instant::now(),
            _dir: dir,
        })
    }

    async fn exchange(&mut self, body: &[u8]) -> Result<Value> {
        self.seq += 1;
        let stdin = self.child.stdin.as_mut().context("session stdin closed")?;
        stdin.write_all(format!("{} ", self.seq).as_bytes()).await?;
        stdin.write_all(body).await?;
        stdin.write_all(b"\n").await?;
        stdin.flush().await?;
        let mut input = (&mut self.stdout).take(MAX_FRAME);
        let mut line = Vec::new();
        loop {
            line.clear();
            let n = input.read_until(b'\n', &mut line).await?;
            ensure!(
                n > 0 && line.ends_with(b"\n"),
                "session closed or reply exceeded 32 MiB"
            );
            if let Some(data) = line.strip_prefix(b"@ase-mcp ") {
                let prefix = format!("{} ", self.seq);
                let raw = data
                    .strip_prefix(prefix.as_bytes())
                    .context("session reply ID mismatch")?;
                let reply: Value = serde_json::from_slice(raw)?;
                ensure!(reply["ok"].is_boolean(), "malformed session reply");
                self.last = Instant::now();
                return Ok(reply);
            }
        }
    }

    async fn stop(mut self, grace: Duration) -> Result<()> {
        drop(self.child.stdin.take());
        if !grace.is_zero()
            && let Ok(status) = timeout(grace, self.child.wait()).await
        {
            let status = status?;
            ensure!(status.success(), "session exited with {status}");
            return Ok(());
        }
        if self.child.try_wait()?.is_none() {
            self.child.kill().await?;
        }
        ensure!(
            grace.is_zero(),
            "session did not exit after EOF and was terminated"
        );
        Ok(())
    }
}

struct Document {
    handle: String,
    id: u64,
    file: Option<PathBuf>,
    review: Option<Review>,
    draft: PathBuf,
    draft_version: Option<writes::Stamp>,
    recovery_error: Option<String>,
}

struct Review {
    revision: String,
    ticket: Option<(String, String)>,
}

pub(crate) fn random_id() -> Result<String> {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes)?;
    Ok(format!("{:032x}", u128::from_ne_bytes(bytes)))
}

impl Document {
    fn original(&self) -> Result<&Path> {
        let review = self.review.as_ref().context("open a session draft first")?;
        let path = self.file.as_deref().context("missing draft origin")?;
        ensure!(
            writes::input_revision(path).as_ref() == Some(&review.revision),
            "Draft original changed on disk. Save to a new native file"
        );
        Ok(path)
    }

    fn owns_draft(&self) -> bool {
        self.draft_version.is_some()
            && writes::stamp(&self.draft).is_ok_and(|stamp| stamp == self.draft_version)
    }

    fn cleanup(&mut self) -> Result<()> {
        self.recovery_error = None;
        if let Some(version) = self.draft_version.take() {
            let Some(current) = writes::stamp(&self.draft)? else {
                return Ok(());
            };
            ensure!(
                current == version,
                "externally modified recovery file retained"
            );
            fs::remove_file(&self.draft).context("draft cleanup failed")?;
        }
        Ok(())
    }
}

pub struct Session {
    worker: Option<Worker>,
    document: Option<Document>,
    pub(crate) recovery: PathBuf,
    limit: Duration,
    grace: Duration,
}

const SELECTION_ACTIONS: &[&str] = &[
    "delete",
    "fill",
    "stroke",
    "move_content",
    "move_bounds",
    "crop",
];

fn unavailable(name: &str) -> bool {
    matches!(
        name,
        "apply_filter"
            | "clipboard"
            | "run_lua"
            | "run_command"
            | "preferences"
            | "duplicate_sprite"
            | "import_sprite_sheet"
            | "view_settings"
    )
}

// Grouped tools can expose both GUI-only and headless operations.
pub fn operation_hint(name: &str) -> Option<String> {
    match name {
        "selection_edit" => Some(format!(
            "Session actions: {}. Moving content requires a transparent image layer.",
            SELECTION_ACTIONS.join(", ")
        )),
        _ if unavailable(name) => Some("Unavailable in session.".to_owned()),
        _ => None,
    }
}

fn check_operation(name: &str, a: &Value) -> Result<()> {
    ensure!(!unavailable(name), "{name} unavailable in session");
    match name {
        "open_sprite" => ensure!(
            a["oneFrame"] != true,
            "session requires the complete document"
        ),
        "selection_edit" => ensure!(
            a["action"]
                .as_str()
                .is_some_and(|s| SELECTION_ACTIONS.contains(&s)),
            "unsupported selection action in session"
        ),
        "copy_cel" => ensure!(a["fromSprite"].is_null(), "session is single-document"),
        "set_sprite_properties" => ensure!(
            a["filename"].is_null(),
            "use save_sprite to rename a session document"
        ),
        "snapshot" => ensure!(
            a["action"] != "restore",
            "restore to a new file using batch"
        ),
        "batch_operations" => {
            for op in a["operations"].as_array().context("missing steps")? {
                check_operation(
                    op["handler"].as_str().context("missing handler")?,
                    &op["args"],
                )?;
            }
        }
        _ => {}
    }
    ensure!(
        name == "close_sprite" || a["save"] != true,
        "use save_sprite for explicit session saves"
    );
    Ok(())
}

pub fn opening(name: &str) -> bool {
    matches!(name, "new_sprite" | "open_sprite")
}

impl Session {
    pub fn new(user: &Path, limit: u64, exit: u64) -> Self {
        Self {
            worker: None,
            document: None,
            recovery: user.join("aseprite-mcp-recovery"),
            limit: Duration::from_millis(limit),
            grace: Duration::from_millis(exit),
        }
    }

    fn refresh(&mut self) -> Result<()> {
        if let Some(w) = &mut self.worker
            && w.child.try_wait()?.is_some()
        {
            self.document = None;
            self.worker = None;
        }
        Ok(())
    }

    fn recovery_files(&self) -> Result<Vec<PathBuf>> {
        let mut drafts = Vec::new();
        if self.recovery.try_exists()? {
            ensure!(
                self.recovery.symlink_metadata()?.is_dir(),
                "invalid recovery directory"
            );
            for entry in self.recovery.read_dir()? {
                let entry = entry?;
                if entry.file_type()?.is_file()
                    && entry.file_name().to_string_lossy().starts_with(PREFIX)
                    && output::native(&entry.path())
                {
                    drafts.push(entry.path());
                    if drafts.len() == 100 {
                        break;
                    }
                }
            }
        }
        Ok(drafts)
    }

    pub fn status(&mut self) -> Result<Value> {
        self.refresh()?;
        let doc = self.document.as_ref();
        // Discovery errors must not hide a live document's handle.
        let (drafts, scan_error) = match self.recovery_files() {
            Ok(files) => (files, None),
            Err(err) => (Vec::new(), Some(format!("{err:#}"))),
        };
        let current = doc.filter(|d| d.owns_draft());
        let error = doc
            .and_then(|d| d.recovery_error.as_deref())
            .or(scan_error.as_deref())
            .or_else(|| {
                (doc.is_some_and(|d| d.draft_version.is_some()) && current.is_none())
                    .then_some("Recovery file changed outside this session")
            });
        Ok(
            json!({"running":self.worker.is_some(),"documentCount":usize::from(doc.is_some()),"pid":self.worker.as_ref().and_then(|w|w.child.id()),
            "handle":doc.map(|d|&d.handle),"file":doc.and_then(|d|d.file.as_ref()),
            "reviewRequired":doc.is_some_and(|d|d.review.is_some()),
            "draft":current.map(|d|&d.draft),
            "recoveryError":error,
            "recoveryDir":self.recovery,"recoveryFiles":drafts,"idleSeconds":IDLE.as_secs()}),
        )
    }

    pub fn tabs(&self) -> Value {
        let mut tabs = Vec::new();
        if let Some(d) = &self.document {
            if let Some(file) = &d.file {
                tabs.push(json!({"id":d.id,"filename":file}));
            }
            tabs.push(json!({"filename":d.draft}));
        }
        Value::Array(tabs)
    }

    pub fn review_file(&self) -> Result<PathBuf> {
        Ok(self
            .document
            .as_ref()
            .context("no draft")?
            .original()?
            .to_owned())
    }

    pub fn issue_review(&mut self, diff: &mut Value) -> Result<()> {
        let doc = self.document.as_mut().context("no draft")?;
        let file = doc.original()?;
        let id = random_id()?;
        let message = format!(
            "Replace the entire original {:?} with the reviewed Aseprite draft? Changed frames: {}. Timing changes: {}. Canvas: {}. Tags: {}. Anchors: {}. Events: {}. Hidden layers and other metadata may also change. Only the disk version is included.",
            file,
            diff["changedFrames"],
            diff["timingChanges"],
            diff["canvasChanged"],
            diff["tagsChanged"],
            diff["anchorsChanged"],
            diff["eventsChanged"]
        );
        doc.review.as_mut().context("no draft")?.ticket = Some((id.clone(), message));
        diff["reviewId"] = json!(id);
        Ok(())
    }

    pub fn take_review(&mut self, a: &Value) -> Result<String> {
        self.refresh()?;
        ensure!(
            a["backend"] == "session"
                && ["file", "copy", "overwrite"]
                    .iter()
                    .all(|k| a[*k].is_null()),
            "reviewId requires backend=session without file, copy or overwrite"
        );
        let doc = self.document.as_mut().context("no draft")?;
        ensure!(a["sprite"] == doc.handle, "stale session handle");
        doc.original()?;
        let review = doc.review.as_mut().context("no draft")?;
        ensure!(
            review
                .ticket
                .as_ref()
                .is_some_and(|(id, _)| a["reviewId"] == *id),
            "missing or stale reviewId; review the draft again"
        );
        Ok(review.ticket.take().context("missing review")?.1)
    }

    pub fn prepare(&mut self, name: &str, a: &mut Value, read_only: bool) -> Result<()> {
        self.refresh()?;
        check_operation(name, a)?;
        if opening(name) {
            ensure!(
                self.document.is_none(),
                "session already has a document; close it first"
            );
        } else {
            let d = self
                .document
                .as_mut()
                .context("session expired or no open document")?;
            ensure!(
                a["sprite"] == d.handle,
                "missing or stale session handle; pass the handle as sprite"
            );
            if let Some(review) = &mut d.review {
                if !read_only || (name == "snapshot" && a["action"] == "review") {
                    review.ticket = None;
                }
                ensure!(
                    name != "close_sprite" || a["save"] != true,
                    "draft requires review before saving"
                );
                if name == "save_sprite" {
                    if a["reviewId"].is_string() {
                        ensure!(a["_approved"] == true, "draft requires human approval");
                        a["file"] = json!(d.original()?);
                    } else {
                        ensure!(
                            a["copy"] != true
                                && a["overwrite"] != true
                                && a["file"]
                                    .as_str()
                                    .is_some_and(|p| output::native(Path::new(p))),
                            "draft requires reviewId or a new native file without copy or overwrite"
                        );
                        a["_freshDraft"] = json!(true);
                    }
                }
            } else {
                ensure!(a["reviewId"].is_null(), "no draft");
            }
            a["sprite"] = json!(d.id);
        }
        Ok(())
    }

    pub async fn shutdown(&mut self) -> Result<()> {
        self.document = None;
        if let Some(w) = self.worker.take() {
            w.stop(self.grace).await?
        }
        Ok(())
    }

    pub async fn idle(&mut self) -> Result<()> {
        self.refresh()?;
        if self.document.is_none()
            && self
                .worker
                .as_ref()
                .is_some_and(|w| w.last.elapsed() >= IDLE)
        {
            self.shutdown().await?;
        }
        Ok(())
    }

    pub async fn start(&mut self, exe: &Path, work: &Path) -> Result<()> {
        if self.worker.is_none() {
            self.worker = Some(Worker::start(exe, work)?);
            let ping = self.request(&json!({"tool":"ping","args":{}})).await?;
            ensure!(
                ping["result"]["ui"] == false && ping["result"]["mode"] == "session",
                "invalid session handshake"
            );
        }
        Ok(())
    }

    pub async fn request(&mut self, req: &Value) -> Result<Value> {
        let body = serde_json::to_vec(req)?;
        ensure!(
            (body.len() as u64) < MAX_FRAME,
            "session request exceeds 32 MiB"
        );
        let worker = self.worker.as_mut().context("session expired")?;
        let res = timeout(self.limit, worker.exchange(&body))
            .await
            .context("session request timed out")
            .and_then(|r| r);
        match res {
            Ok(v) => check_reply(v),
            Err(e) => {
                self.document = None;
                if let Some(w) = self.worker.take() {
                    w.stop(Duration::ZERO).await?;
                }
                Err(e.context(
                    "session lost; check files and get_status recoveryFiles before retrying",
                ))
            }
        }
    }

    async fn checkpoint(&mut self) -> Result<Option<String>> {
        let doc = self.document.as_ref().context("missing session document")?;
        fs::create_dir_all(&self.recovery)?;
        ensure!(
            self.recovery.symlink_metadata()?.is_dir(),
            "invalid recovery directory"
        );
        let stage = tempfile::tempdir_in(&self.recovery)?;
        #[cfg(windows)]
        windows::make_private(stage.path())?;
        let next = stage.path().join("next.aseprite");
        let req = json!({"tool":"snapshot","args":{"action":"create","sprite":doc.id,"file":next}});
        self.request(&req).await?;
        output::check_native(&next)?;
        output::make_private(&next)?;
        let doc = self
            .document
            .as_mut()
            .context("session expired during checkpoint")?;
        let mut warning = None;
        if doc.owns_draft() {
            fs::rename(next, &doc.draft)?;
        } else {
            // Never claim a replacement dropped at our old path. Keep the
            // handle in the new name so recovery still works after a crash.
            let path = if doc.draft_version.is_some() || doc.draft.symlink_metadata().is_ok() {
                let path = self
                    .recovery
                    .join(format!("{}-{}.aseprite", doc.handle, random_id()?));
                warning = Some(format!(
                    "Recovery file changed externally. New draft: {}",
                    path.display()
                ));
                path
            } else {
                doc.draft.clone()
            };
            fs::hard_link(&next, &path)?;
            doc.draft = path;
            // Removing the staging link changes ctime. Stamp only afterwards.
            fs::remove_file(&next)?;
        }
        doc.draft_version = writes::stamp(&doc.draft)?;
        ensure!(doc.draft_version.is_some(), "recovery file disappeared");
        doc.recovery_error = None;
        Ok(warning)
    }

    // Called only after publication and (where needed) finish_save.
    pub async fn complete(
        &mut self,
        name: &str,
        a: &Value,
        read_only: bool,
        reply: &mut Value,
    ) -> Result<()> {
        if opening(name) {
            let id = reply["result"]["id"]
                .as_u64()
                .context("missing session sprite ID")?;
            let handle = format!("{PREFIX}{}", random_id()?);
            self.document = Some(Document {
                id,
                review: a["_draftRevision"].as_str().map(|revision| Review {
                    revision: revision.to_owned(),
                    ticket: None,
                }),
                draft_version: None,
                recovery_error: None,
                draft: self.recovery.join(format!("{handle}.aseprite")),
                handle,
                file: a["file"].as_str().map(PathBuf::from),
            });
        }
        let doc = self.document.as_mut().context("session document lost")?;
        if opening(name) && doc.review.is_some() {
            doc.original()?;
            reply["result"]["reviewRequired"] = json!(true);
        }
        if opening(name)
            || name == "get_sprite_info"
            || (reply["result"].get("hasFile").is_some() && reply["result"]["id"] == doc.id)
        {
            reply["result"]["handle"] = json!(doc.handle);
            reply["result"]["id"] = json!(doc.handle);
        }
        // Nested document summaries also expose only the connection-bound handle.
        if let Some(sprite) = reply["result"].get_mut("sprite")
            && sprite["id"] == doc.id
        {
            sprite["id"] = json!(doc.handle);
        }
        let saved = name == "save_sprite" && a["copy"] != true;
        if saved {
            doc.file = a["file"].as_str().map(PathBuf::from);
            if let Some(review) = &mut doc.review {
                if a["reviewId"].is_string() {
                    review.revision = a["_published"]
                        .as_str()
                        .context("missing published revision")?
                        .to_owned();
                } else {
                    doc.review = None;
                }
                reply["result"]["reviewRequired"] = json!(doc.review.is_some());
            }
        }
        let warning = if saved || name == "close_sprite" {
            let cleanup = doc.cleanup();
            if name == "close_sprite" {
                self.document = None;
            }
            cleanup
                .err()
                .map(|e| format!("Document saved or closed. {e:#}"))
        } else if !read_only
            && name != "open_sprite"
            && !(name == "new_sprite" && a["file"].is_string())
        {
            match self.checkpoint().await {
                Ok(warning) => warning,
                Err(e) if opening(name) => return Err(e.context("cannot initialize recovery copy")),
                Err(e) => {
                    let Some(doc) = self.document.as_mut() else {
                        return Err(e);
                    };
                    let message = format!("Edit applied. Recovery copy failed: {e:#}");
                    doc.recovery_error = Some(message.clone());
                    Some(message)
                }
            }
        } else {
            None
        };
        if let Some(message) = warning {
            if reply["result"].is_object() {
                reply["result"]["recoveryWarning"] = json!(message);
            } else {
                reply["recoveryWarning"] = json!(message);
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn external_draft_is_not_owned_or_removed() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let mut session = Session::new(tmp.path(), 1000, 1000);
        fs::create_dir(&session.recovery)?;
        let draft = session.recovery.join("ase-session-example.aseprite");
        fs::write(&draft, b"ours")?;
        session.document = Some(Document {
            id: 1,
            handle: "ase-session-example".into(),
            review: None,
            file: None,
            draft_version: writes::stamp(&draft)?,
            draft: draft.clone(),
            recovery_error: None,
        });
        assert_eq!(session.status()?["draft"], json!(draft));
        fs::write(&draft, b"modified by another program")?;
        let status = session.status()?;
        assert!(status["draft"].is_null() && status["recoveryError"].is_string());
        let doc = session.document.as_mut().unwrap();
        assert!(doc.cleanup().is_err());
        doc.cleanup()?;
        assert_eq!(fs::read(draft)?, b"modified by another program");
        Ok(())
    }

    #[test]
    fn check_nested_scope() {
        for handler in [
            "apply_filter",
            "clipboard",
            "run_lua",
            "run_command",
            "preferences",
        ] {
            let batch = json!({"operations":[{"handler":handler,"args":{}}]});
            assert!(check_operation("batch_operations", &batch).is_err());
        }
        assert!(check_operation("copy_cel", &json!({"fromSprite":3})).is_err());
        assert!(check_operation("set_palette", &json!({"fromSprite":true})).is_ok());
    }

    #[tokio::test]
    #[ignore = "requires installed Aseprite"]
    async fn idle_preserves_open_documents_and_reaps_empty_worker() -> Result<()> {
        let e = Editor::new().await?;
        e.call(
            "new_sprite",
            json!({"backend":"session","width":2,"height":2}),
            false,
        )
        .await?;
        let handle = {
            let mut s = e.session.lock().await;
            s.worker.as_mut().unwrap().last = Instant::now() - IDLE;
            s.idle().await?;
            assert!(s.worker.is_some());
            s.document.as_ref().unwrap().handle.clone()
        };
        e.call(
            "close_sprite",
            json!({"backend":"session","sprite":handle,"discardChanges":true}),
            false,
        )
        .await?;
        let mut s = e.session.lock().await;
        s.idle().await?;
        assert!(s.worker.is_some());
        s.worker.as_mut().unwrap().last = Instant::now() - IDLE;
        s.idle().await?;
        assert!(s.worker.is_none());
        Ok(())
    }
}
