// Aseprite can report success even when the filesystem rejected the write.
// Render sequences and sheets privately, then publish only complete sets.
use super::*;
#[cfg(unix)]
use std::os::unix::fs::MetadataExt;
use std::{
    fs::{self, File},
    io::ErrorKind,
    path::{Path, PathBuf},
};

pub(crate) type Identity = (u64, u128);

#[cfg(unix)]
pub(crate) fn identity(path: &Path) -> Result<Identity> {
    let m = path.metadata()?;
    Ok((m.dev(), m.ino().into()))
}
#[cfg(windows)]
pub(crate) use crate::windows::identity;

#[derive(Clone, PartialEq)]
pub(crate) struct Stamp {
    pub id: Identity,
    pub bytes: u64,
    pub modified: (i64, i64),
    pub changed: (i64, i64),
}
impl Stamp {
    // Lua numbers cannot represent all inode numbers or nanosecond timestamps.
    fn revision(&self) -> String {
        format!(
            "{}:{}:{}:{:?}:{:?}",
            self.id.0, self.id.1, self.bytes, self.modified, self.changed
        )
    }
}
pub fn input_revision(path: &Path) -> Option<String> {
    stamp(path).ok().flatten().map(|s| s.revision())
}
pub(crate) fn stamp(path: &Path) -> Result<Option<Stamp>> {
    match path.symlink_metadata() {
        Ok(m) => {
            ensure!(m.is_file(), "invalid output file: {}", path.display());
            #[cfg(unix)]
            let stamp = Stamp {
                id: (m.dev(), m.ino().into()),
                bytes: m.len(),
                modified: (m.mtime(), m.mtime_nsec()),
                changed: (m.ctime(), m.ctime_nsec()),
            };
            #[cfg(windows)]
            let stamp = windows::revision(path)?;
            Ok(Some(stamp))
        }
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}
fn validate(path: &Path, before: Option<&Stamp>) -> Result<()> {
    let current = stamp(path)?;
    ensure!(
        current.is_some() && current.as_ref() != before,
        "Save failed: no new or updated output for {}",
        path.display()
    );
    ensure!(
        current.is_some_and(|m| m.bytes > 0),
        "empty output: {}",
        path.display()
    );
    if output::native(path) {
        output::check_native(path)?;
    }
    Ok(())
}

struct Target {
    path: PathBuf,
    before: Option<Stamp>,
    stage: tempfile::TempDir,
}

struct Product {
    src: PathBuf,
    dest: PathBuf,
    before: Option<Stamp>,
    backup: Option<tempfile::NamedTempFile>,
}

impl Target {
    fn staged_path(&self) -> Result<PathBuf> {
        Ok(self
            .stage
            .path()
            .join(self.path.file_name().context("missing output name")?))
    }

    fn products(&self, expected: Option<u64>, sequence: bool) -> Result<Vec<Product>> {
        let mut products = Vec::new();
        for entry in self.stage.path().read_dir()? {
            let entry = entry?;
            let src = entry.path();
            validate(&src, self.before.as_ref())?;
            let dest = self.path.with_file_name(entry.file_name());
            let before = if dest == self.path {
                self.before.clone()
            } else {
                stamp(&dest)?
            };
            products.push(Product {
                src,
                dest,
                before,
                backup: None,
            });
        }
        ensure!(
            !products.is_empty(),
            "Save failed: no files for {}",
            self.path.display()
        );
        if let Some(n) = expected {
            ensure!(
                products.len() as u64 == n,
                "Incomplete output for {}: expected {n} files, got {}",
                self.path.display(),
                products.len()
            );
        }
        ensure!(
            sequence || (products.len() == 1 && products[0].dest == self.path),
            "Document save requires one file at {}. Use export_assets or save_sprite with copy=true for a sequence",
            self.path.display()
        );
        products.sort_by(|l, r| l.dest.cmp(&r.dest));
        Ok(products)
    }
}

// A moved file can still have an open tab. Resolve directory aliases even
// when the final component no longer exists.
fn resolved(path: &Path) -> PathBuf {
    if let Ok(p) = path.canonicalize() {
        return p;
    }
    if let (Some(dir), Some(file)) = (path.parent(), path.file_name())
        && let Ok(dir) = dir.canonicalize()
    {
        return dir.join(file);
    }
    path.to_owned()
}

// Sequence members share their staged target's parent. Resolve the parent
// as well as the leaf so directory aliases cannot redirect a normal writer.
pub fn outside_recovery(path: &Path, recovery: &Path) -> Result<()> {
    let root = resolved(recovery);
    let dest = resolved(path);
    ensure!(
        !path.starts_with(recovery) && !dest.starts_with(&root),
        "Reserved recovery directory. Restore a draft to a new file first"
    );
    #[cfg(windows)]
    for dir in dest.ancestors() {
        ensure!(
            !windows::same_name(dir, &root)?,
            "Reserved recovery directory"
        );
    }
    Ok(())
}

fn aliases(left: &Path, right: &Path) -> Result<bool> {
    if left.try_exists()? && right.try_exists()? {
        return Ok(identity(left)? == identity(right)?);
    }
    #[cfg(windows)]
    return windows::same_name(&resolved(left), &resolved(right));
    #[cfg(unix)]
    {
        // A deleted or moved file has no identity, but its parent can still
        // have aliases (e.g. /var and /private/var on macOS).
        let (left, right) = (resolved(left), resolved(right));
        Ok(left == right
            || (cfg!(target_os = "macos") && left.as_os_str().eq_ignore_ascii_case(&right)))
    }
}

fn distinct(left: &Path, right: &Path) -> Result<()> {
    ensure!(
        !aliases(left, right)?,
        "Output paths must be distinct: {} and {}",
        left.display(),
        right.display()
    );
    Ok(())
}

// All destinations are checked before the first rename. Keep rollback files
// outside the staging directories so a failed restore can be recovered.
fn publish(products: &mut [Product]) -> Result<()> {
    for p in products.iter_mut() {
        ensure!(
            stamp(&p.dest)? == p.before,
            "File changed on disk: {}",
            p.dest.display()
        );
        if p.before.is_some() {
            let backup = tempfile::NamedTempFile::new_in(
                p.dest.parent().context("missing output directory")?,
            )?;
            #[cfg(windows)]
            windows::preserve_acl(&p.dest, &[backup.path(), &p.src])?;
            fs::copy(&p.dest, backup.path())?;
            fs::set_permissions(&p.src, backup.as_file().metadata()?.permissions())?;
            p.backup = Some(backup);
        }
    }
    for i in 0..products.len() {
        let p = &products[i];
        let write = stamp(&p.dest).and_then(|current| {
            ensure!(current == p.before, "File changed on disk");
            if p.backup.is_some() {
                fs::rename(&p.src, &p.dest)?;
            } else {
                fs::hard_link(&p.src, &p.dest)?;
            }
            Ok(())
        });
        if let Err(e) = write {
            let mut message = format!("Failed to publish {}: {e}", p.dest.display());
            for old in products[..i].iter_mut().rev() {
                if let Some(b) = old.backup.take() {
                    if let Err(mut e) = b.persist(&old.dest) {
                        let path = e.file.path().display().to_string();
                        message.push_str(&format!(
                            "; failed to restore {}: {}, backup {path}",
                            old.dest.display(),
                            e.error
                        ));
                        // Even if persistence failed, leave the original contents on disk.
                        e.file.disable_cleanup(true);
                    }
                } else if let Err(err) = fs::remove_file(&old.dest) {
                    message.push_str(&format!("; failed to remove {}: {err}", old.dest.display()));
                }
            }
            anyhow::bail!(message)
        }
    }
    Ok(())
}

#[cfg(windows)]
type DirectoryLock = File;

#[cfg(unix)]
struct DirectoryLock(File);

#[cfg(unix)]
impl Drop for DirectoryLock {
    fn drop(&mut self) {
        // A concurrent fork can keep the open file description alive until exec.
        if let Err(err) = self.0.unlock() {
            eprintln!("unlock output directory: {err}");
        }
    }
}

#[derive(Default)]
pub struct Writes {
    persistent: bool,
    create_only: bool,
    outputs: Vec<Target>,
    writeback: Option<Target>,
    sequence: bool,
    source: Option<PathBuf>,
    protected: Vec<PathBuf>,
    locks: HashMap<Identity, DirectoryLock>,
}
impl Writes {
    // A batch document owns its original name only. A metadata rename
    // does not grant permission to replace another document.
    fn batch_save_as(a: &Value, target: &Path) -> bool {
        !a["sprite"]
            .as_str()
            .is_some_and(|s| resolved(Path::new(s)) == resolved(target))
    }

    fn target(&mut self, path: &Path) -> Result<Target> {
        #[cfg(windows)]
        windows::check_path(path)?;
        let dir = path.parent().context("invalid output path")?;
        fs::create_dir_all(dir)
            .with_context(|| format!("invalid output directory: {}", dir.display()))?;
        let dir = dir.canonicalize()?;
        #[cfg(windows)]
        let dir = windows::editor_path(&dir)?;
        ensure!(dir.is_dir(), "invalid output directory: {}", dir.display());
        if let std::collections::hash_map::Entry::Vacant(e) = self.locks.entry(identity(&dir)?) {
            #[cfg(unix)]
            let file = {
                let file = File::open(&dir)?;
                file.try_lock()
                    .with_context(|| format!("output directory busy: {}", dir.display()))?;
                DirectoryLock(file)
            };
            #[cfg(windows)]
            let file = windows::lock(&dir)
                .with_context(|| format!("output directory busy: {}", dir.display()))?;
            e.insert(file);
        }
        let path = dir.join(path.file_name().context("invalid output name")?);
        let before = stamp(&path)?;
        let stage = tempfile::tempdir_in(&dir)?;
        Ok(Target {
            path,
            before,
            stage,
        })
    }

    pub fn begin(name: &str, a: &mut Value, persistent: bool, read_only: bool) -> Result<Self> {
        let mut w = Self {
            persistent,
            create_only: a["overwrite"] != true
                && matches!(
                    name,
                    "new_sprite" | "duplicate_sprite" | "import_sprite_sheet" | "save_sprite"
                ),
            sequence: name == "export" || (name == "save_sprite" && a["copy"] == true),
            ..Self::default()
        };
        let fields: &[&str] = match name {
            "export_sprite_sheet" => &["textureFilename", "dataFilename"],
            "import_sprite_sheet" => &["saveAs"],
            "export" if a["filenameFormat"].is_string() => &["filenameFormat"],
            "save_sprite" | "new_sprite" | "duplicate_sprite" | "export" | "save_palette" => {
                &["file"]
            }
            "clipboard" if a["action"] == "get_image" => &["out"],
            "select" if a["action"] == "save" => &["file"],
            _ => &[],
        };
        // Protect the input of every output-producing operation by default.
        // Only an actual document save may replace its own source.
        if !fields.is_empty() && (name != "save_sprite" || w.sequence) {
            let input = if name == "import_sprite_sheet" {
                "file"
            } else {
                "sprite"
            };
            w.source = a[input]
                .as_str()
                .map(Path::new)
                .filter(|p| p.is_absolute())
                .map(resolved);
        }
        for &field in fields {
            if let Some(p) = a[field].as_str() {
                let target = w.target(Path::new(p))?;
                w.check_destination(&target.path)?;
                // Persistent saves are authorized by the editor's tracked
                // source revision. A batch save owns only its input path.
                if persistent && name == "save_sprite" && !w.sequence {
                    a["_revision"] = json!(target.before.as_ref().map(Stamp::revision));
                    w.create_only = false;
                } else if name == "save_sprite" && !w.sequence {
                    w.create_only &= Self::batch_save_as(a, &target.path);
                }
                if let Some(first) = w.outputs.first() {
                    distinct(&first.path, &target.path)?;
                }
                a["_stage"][field] = json!(target.staged_path()?);
                w.outputs.push(target);
            }
        }
        if !persistent
            && !read_only
            && fields.is_empty()
            && a["save"] != false
            && let Some(p) = a["filename"].as_str().or_else(|| a["sprite"].as_str())
            && Path::new(p).is_absolute()
        {
            let path = Path::new(p);
            let target = w.target(path)?;
            // Resolve the same parent for the editor, directory lock and publisher.
            // Keep the basename intact so a symlink cannot redirect the write.
            let key = if a["filename"].is_string() {
                w.create_only = Self::batch_save_as(a, &target.path);
                "filename"
            } else {
                "sprite"
            };
            a[key] = json!(target.path);
            a["_stage"]["writeback"] = json!(target.staged_path()?);
            w.writeback = Some(target);
        }
        Ok(w)
    }

    pub fn has_outputs(&self) -> bool {
        !self.outputs.is_empty() || self.writeback.is_some()
    }

    pub fn protect_recovery(&self, recovery: &Path, args: &Value) -> Result<()> {
        for t in self.outputs.iter().chain(&self.writeback) {
            outside_recovery(&t.path, recovery)?;
        }
        if let Some(file) = args["filename"].as_str() {
            outside_recovery(Path::new(file), recovery)?;
        }
        Ok(())
    }

    pub fn published_revision(&mut self) -> Result<String> {
        let target = self.outputs.pop().context("missing document output")?;
        // Dropping a staging hard link changes ctime. Keep the directory lock.
        drop(target.stage);
        Ok(stamp(&target.path)?
            .context("Published file disappeared")?
            .revision())
    }

    fn collect_open(&mut self, tabs: &Value, binding: Option<&Value>) -> Result<()> {
        for tab in tabs.as_array().context("missing open documents")? {
            let file = Path::new(tab["filename"].as_str().context("missing filename")?);
            if !file.is_absolute() {
                continue;
            }
            let owner = binding.filter(|args| match &args["sprite"] {
                Value::Null => tab["active"] == true,
                Value::Number(_) => tab["id"] == args["sprite"],
                Value::String(s) => {
                    Path::new(s) == file || file.file_name().is_some_and(|f| f == s.as_str())
                }
                _ => false,
            });
            for path in [Some(file), tab["original"].as_str().map(Path::new)]
                .into_iter()
                .flatten()
            {
                if let Some(args) = owner {
                    if let Some(dest) = args["file"].as_str().map(Path::new)
                        && dest != path
                        && aliases(dest, path)?
                    {
                        anyhow::bail!("Output aliases an open sprite: {}", dest.display());
                    }
                } else {
                    self.protected.push(resolved(path));
                }
            }
        }
        Ok(())
    }

    pub fn check_new_outputs(tabs: &Value, paths: &[&Path]) -> Result<()> {
        let mut guard = Self::default();
        guard.collect_open(tabs, None)?;
        for path in paths {
            guard.check_destination(&resolved(path))?;
        }
        Ok(())
    }

    // Numeric document IDs and the active tab are local to one editor.
    pub fn protect_other(&mut self, args: &Value, tabs: &Value) -> Result<()> {
        self.collect_open(tabs, None)?;
        self.check_open_destinations(args)
    }

    // Check named destinations before dispatch and actual products before publication.
    pub fn protect_open(&mut self, name: &str, args: &Value, tabs: &Value) -> Result<()> {
        let binding = self.persistent
            && (name == "set_sprite_properties" || (name == "save_sprite" && !self.sequence));
        self.collect_open(tabs, binding.then_some(args))?;
        self.check_open_destinations(args)
    }
    fn check_open_destinations(&self, args: &Value) -> Result<()> {
        for output in &self.outputs {
            self.check_destination(&output.path)?;
        }
        if let Some(target) = &self.writeback {
            self.check_destination(&target.path)?;
        }
        if let Some(file) = args["filename"].as_str() {
            self.check_destination(Path::new(file))?;
        }
        Ok(())
    }

    fn check_destination(&self, dest: &Path) -> Result<()> {
        if let Some(source) = &self.source {
            distinct(source, dest)?;
        }
        for path in &self.protected {
            ensure!(
                !aliases(dest, path)?,
                "Output belongs to an open sprite: {}",
                dest.display()
            );
        }
        Ok(())
    }

    pub fn verify(&self, name: &str, mut response: Value) -> Result<Value> {
        let expected = response
            .as_object_mut()
            .and_then(|o| o.remove("expectedFiles"))
            .and_then(|v| v.as_u64());
        let mut products = Vec::new();
        for target in &self.outputs {
            let items = target.products(
                if name == "export_sprite_sheet" {
                    Some(1)
                } else {
                    expected
                },
                self.sequence,
            )?;
            if matches!(name, "save_sprite" | "export") {
                if name == "save_sprite"
                    && self.sequence
                    && !items.iter().any(|p| p.dest == target.path)
                {
                    response["result"]
                        .as_object_mut()
                        .context("missing save result")?
                        .remove("saved");
                }
                response["result"]["files"] =
                    json!(items.iter().map(|p| &p.dest).collect::<Vec<_>>());
            }
            products.extend(items);
        }
        if let Some(saved) = response["saved"].as_array() {
            for p in saved {
                let path = Path::new(p.as_str().context("invalid saved path")?);
                if let Some(t) = &self.writeback {
                    ensure!(
                        path == t.path,
                        "Unexpected writeback path: {}",
                        path.display()
                    );
                    products.extend(t.products(expected, false)?);
                } else {
                    validate(path, None)?;
                }
            }
        }
        for item in &products {
            self.check_destination(&item.dest)?;
            ensure!(
                !self.create_only || item.before.is_none(),
                "File already exists: {}. To replace it, use create_sprite or save_sprite with overwrite=true",
                item.dest.display()
            );
        }
        publish(&mut products)?;
        Ok(response)
    }
}

#[test]
fn creation_and_batch_save_as_require_consent() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let input = dir.path().join("source.png");
    let dest = dir.path().join("other.png");
    fs::write(&input, b"input")?;
    for (tool, key) in [
        ("new_sprite", "file"),
        ("duplicate_sprite", "file"),
        ("import_sprite_sheet", "saveAs"),
        ("save_sprite", "file"),
    ] {
        fs::write(&dest, b"original")?;
        for overwrite in [false, true] {
            let mut args = json!({"sprite":input,"file":input,"overwrite":overwrite});
            args[key] = json!(dest);
            let writes = Writes::begin(tool, &mut args, false, false)?;
            fs::write(args["_stage"][key].as_str().unwrap(), b"replacement")?;
            let result = writes.verify(tool, json!({"result":{}}));
            if overwrite {
                result?;
                assert_eq!(fs::read(&dest)?, b"replacement");
            } else {
                assert!(result.unwrap_err().to_string().contains("overwrite=true"));
                assert_eq!(fs::read(&dest)?, b"original");
            }
            assert_eq!(fs::read(&input)?, b"input");
        }
    }
    let mut args = json!({"sprite":input,"file":input});
    let writes = Writes::begin("save_sprite", &mut args, false, false)?;
    fs::write(args["_stage"]["file"].as_str().unwrap(), b"updated")?;
    writes.verify("save_sprite", json!({"result":{}}))?;
    assert_eq!(fs::read(input)?, b"updated");
    Ok(())
}

#[test]
fn hold_directory_lock_until_live_acknowledgement() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("doc.png");
    let mut args = json!({"file":file});
    let mut writes = Writes::begin("save_sprite", &mut args, true, false)?;
    fs::write(args["_stage"]["file"].as_str().unwrap(), b"pixels")?;
    writes.verify("save_sprite", json!({"result":{}}))?;
    assert_eq!(writes.published_revision()?, input_revision(&file).unwrap());
    let another = || Writes::begin("save_palette", &mut json!({"file":file}), false, false);
    assert!(another().is_err());
    // Model a concurrent fork holding a copy of this descriptor until exec.
    #[cfg(unix)]
    let _inherited = writes.locks.values().next().unwrap().0.try_clone()?;
    drop(writes);
    another()?;
    Ok(())
}

#[test]
fn reject_late_source_alias_for_single_exports() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let source = dir.path().join("art.png");
    fs::write(&source, b"original")?;
    for (name, field, action) in [
        ("save_palette", "file", ""),
        ("select", "file", "save"),
        ("clipboard", "out", "get_image"),
    ] {
        let dest = dir.path().join(format!("{name}.png"));
        let mut args = json!({"sprite":source, "action":action, (field):dest});
        let writes = Writes::begin(name, &mut args, false, false)?;
        let stage = Path::new(args["_stage"][field].as_str().unwrap());
        assert_ne!(stage, dest);
        fs::write(stage, b"output")?;
        fs::hard_link(&source, &dest)?;
        let err = writes.verify(name, json!({})).unwrap_err();
        assert!(err.to_string().contains("distinct"));
        assert_eq!(fs::read(&dest)?, b"original");
    }
    Ok(())
}

#[test]
fn protect_moved_tab_through_directory_alias() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let link = dir.path().join("link");
    #[cfg(unix)]
    std::os::unix::fs::symlink(dir.path(), &link)?;
    #[cfg(windows)]
    {
        // Junctions need no developer mode or symlink privilege.
        let status = std::process::Command::new("cmd.exe")
            .current_dir(dir.path())
            .args(["/D", "/C", "mklink", "/J", "link", "."])
            .status()?;
        ensure!(status.success(), "creating junction failed");
    }
    let tabs = json!([{"filename":dir.path().join("moved.png")}]);
    let recovery = dir.path().join("recovery");
    fs::create_dir(&recovery)?;
    assert!(outside_recovery(&link.join("recovery").join("draft.aseprite"), &recovery).is_err());
    outside_recovery(&link.join("recovery-copy.aseprite"), &recovery)?;
    let err = Writes::check_new_outputs(&tabs, &[&link.join("moved.png")]).unwrap_err();
    assert!(err.to_string().contains("open sprite"));
    let mut rename = json!({"sprite":1, "filename":link.join("moved.png")});
    let mut writes = Writes::begin("set_sprite_properties", &mut rename, true, false)?;
    assert!(writes.protect_other(&rename, &tabs).is_err());
    rename["filename"] = json!(link.join("new.png"));
    writes.protect_other(&rename, &tabs)?;
    Writes::check_new_outputs(&tabs, &[&link.join("new.png")])
}

#[test]
fn batch_rename_preserves_existing_files() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let source = dir.path().join("input.png");
    let other = dir.path().join("existing.png");
    fs::write(&source, b"original")?;
    fs::write(&other, b"untouched")?;
    for dest in [&other, &source] {
        let mut args = json!({"sprite":source, "filename":dest});
        let w = Writes::begin("set_sprite_properties", &mut args, false, false)?;
        fs::write(args["_stage"]["writeback"].as_str().unwrap(), b"edited")?;
        let result = w.verify("set_sprite_properties", json!({"saved":[args["filename"]]}));
        if dest == &other {
            assert!(result.unwrap_err().to_string().contains("already exists"));
            assert_eq!(fs::read(&source)?, b"original");
        } else {
            result?;
            assert_eq!(fs::read(&source)?, b"edited");
        }
        assert_eq!(fs::read(&other)?, b"untouched");
    }
    Ok(())
}

#[test]
fn protect_open_sequence_members_and_aliases() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let open = dir.path().join("sheet2.png");
    let alias = dir.path().join("alias.png");
    fs::write(&open, b"keep")?;
    fs::hard_link(&open, &alias)?;
    let tabs = json!([{"id":3,"filename":open}]);
    let mut args = json!({"sprite":4,"file":alias});
    let mut w = Writes::begin("save_sprite", &mut args, true, false)?;
    assert!(w.protect_open("save_sprite", &args, &tabs).is_err());
    drop(w);
    let mut args = json!({"sprite":4,"file":dir.path().join("sheet.png")});
    let mut w = Writes::begin("export", &mut args, true, true)?;
    w.protect_open("export", &args, &tabs)?;
    let stage = Path::new(args["_stage"]["file"].as_str().unwrap());
    for n in [1, 2] {
        fs::write(stage.with_file_name(format!("sheet{n}.png")), b"new")?;
    }
    let err = w.verify("export", json!({"expectedFiles":2})).unwrap_err();
    assert!(err.to_string().contains("open sprite"));
    assert_eq!(fs::read(open)?, b"keep");
    assert!(!dir.path().join("sheet1.png").exists());
    Ok(())
}

#[test]
fn reject_redirected_single_document() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let mut args = json!({"file":dir.path().join("out.png")});
    let w = Writes::begin("save_sprite", &mut args, true, false)?;
    let stage = Path::new(args["_stage"]["file"].as_str().unwrap());
    fs::write(stage.with_file_name("out1.png"), b"new")?;
    let err = w
        .verify("save_sprite", json!({"expectedFiles":1}))
        .unwrap_err();
    assert!(err.to_string().contains("requires one file"));
    assert!(!dir.path().join("out1.png").exists());
    Ok(())
}

#[test]
fn live_native_save_requires_a_staged_file() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("doc.aseprite");
    fs::write(&file, b"original")?;
    let mut args = json!({"file":file});
    let writes = Writes::begin("save_sprite", &mut args, true, false)?;
    let stage = Path::new(args["_stage"]["file"].as_str().unwrap());
    assert_ne!(stage, file);
    fs::write(stage, b"incomplete")?;
    let err = writes
        .verify("save_sprite", json!({"pendingSave":stage}))
        .unwrap_err();
    assert!(err.to_string().contains("invalid or incomplete"));
    assert_eq!(fs::read(file)?, b"original");
    Ok(())
}

#[test]
fn reject_truncated_sequence_before_publication() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("out.png");
    let first = dir.path().join("out1.png");
    fs::write(&first, b"original")?;
    let mut args = json!({"file":file});
    let writes = Writes::begin("export", &mut args, false, false)?;
    let stage = Path::new(args["_stage"]["file"].as_str().unwrap());
    fs::write(stage.with_file_name("out1.png"), b"new")?;
    let err = writes
        .verify("export", json!({"expectedFiles":2}))
        .unwrap_err();
    assert!(err.to_string().contains("expected 2 files, got 1"));
    assert_eq!(fs::read(first)?, b"original");
    Ok(())
}

#[test]
fn failed_publication_restores_old_files_and_removes_new_ones() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let mut products = ["old", "new", "missing"].map(|name| Product {
        src: dir.path().join(format!("stage-{name}")),
        dest: dir.path().join(name),
        before: None,
        backup: None,
    });
    fs::write(&products[0].dest, b"original")?;
    products[0].before = stamp(&products[0].dest)?;
    fs::write(&products[0].src, b"overwrite")?;
    fs::write(&products[1].src, b"create")?;
    let err = publish(&mut products).unwrap_err();
    assert!(err.to_string().contains("Failed to publish"), "{err:#}");
    assert_eq!(fs::read(&products[0].dest)?, b"original");
    assert!(!products[1].dest.exists());
    assert!(!products[2].dest.exists());
    Ok(())
}

#[test]
fn reject_changes_during_render() -> Result<()> {
    let dir = tempfile::tempdir()?;
    for exists in [false, true] {
        let file = dir.path().join("art.png");
        if exists {
            fs::write(&file, b"original")?;
            File::options()
                .write(true)
                .open(&file)?
                .set_modified(std::time::UNIX_EPOCH)?;
        }
        let mut args = json!({"sprite":file});
        let w = Writes::begin("draw", &mut args, false, false)?;
        fs::write(args["_stage"]["writeback"].as_str().unwrap(), b"render")?;
        fs::write(&file, b"external")?;
        // Echo the path sent to the editor, including resolved parent symlinks.
        let err = w
            .verify("draw", json!({"saved":[args["sprite"]]}))
            .unwrap_err();
        assert!(err.to_string().contains("changed on disk"), "{err:#}");
        assert_eq!(fs::read(&file)?, b"external");
    }
    Ok(())
}

#[test]
fn verify_write_not_just_presence() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("out.aseprite");
    std::fs::write(&file, b"old")?;
    let before = stamp(&file)?;
    let verify = || validate(&file, before.as_ref());
    assert!(
        verify()
            .unwrap_err()
            .to_string()
            .contains("no new or updated output")
    );
    std::fs::write(&file, [])?;
    assert!(verify().unwrap_err().to_string().contains("empty output"));
    std::fs::write(&file, [0; 128])?;
    assert!(
        verify()
            .unwrap_err()
            .to_string()
            .contains("invalid or incomplete")
    );
    Ok(())
}

#[test]
fn foreign_document_never_inherits_save_or_rename_rights() -> Result<()> {
    let tmp = tempfile::tempdir()?;
    let path = tmp.path().join("held.aseprite");
    let tabs = json!([{"id":3,"active":true,"filename":path}]);
    let mut save = json!({"sprite":3,"file":path});
    let mut writes = Writes::begin("save_sprite", &mut save, true, false)?;
    writes.protect_open("save_sprite", &save, &tabs)?;
    assert!(writes.protect_other(&save, &tabs).is_err());
    let mut rename = json!({"sprite":3,"filename":path});
    let mut writes = Writes::begin("set_sprite_properties", &mut rename, true, false)?;
    assert!(writes.protect_other(&rename, &tabs).is_err());
    Ok(())
}
