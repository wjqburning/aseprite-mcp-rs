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

#[derive(Debug, Clone, PartialEq)]
pub(crate) struct Stamp {
    pub id: Identity,
    pub bytes: u64,
    pub modified: (i64, i64),
    pub changed: (i64, i64),
}
impl Stamp {
    pub(crate) fn required(path: &Path) -> Result<Self> {
        stamp(path)?.with_context(|| format!("File disappeared: {}", path.display()))
    }

    // A rename or dropping the staging hard link can change ctime. Bind the
    // published revision to the staged file before accepting its new ctime.
    pub(crate) fn published(&self, path: &Path) -> Result<Self> {
        let current = Self::required(path)?;
        ensure!(
            (current.id, current.bytes, current.modified) == (self.id, self.bytes, self.modified),
            "File changed on disk during publication: {}",
            path.display()
        );
        Ok(current)
    }

    // Lua numbers cannot represent all inode numbers or nanosecond timestamps.
    pub(crate) fn revision(&self) -> String {
        format!(
            "{}:{}:{}:{:?}:{:?}",
            self.id.0, self.id.1, self.bytes, self.modified, self.changed
        )
    }
}
// Keep file IDs lossless across the Lua boundary, even on Windows.
fn revision_identity(revision: &str) -> Result<Identity> {
    let mut parts = revision.splitn(3, ':');
    let volume = parts.next().context("missing volume")?.parse()?;
    let id = parts.next().context("missing file ID")?.parse()?;
    ensure!(parts.next().is_some(), "invalid file revision");
    Ok((volume, id))
}

// A read may follow a symbolic link. A write still requires a regular leaf.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, serde::Serialize, serde::Deserialize)]
pub(crate) struct Source {
    pub file: PathBuf,
    pub resolved: PathBuf,
    pub revision: String,
}
impl Source {
    fn location(path: &Path) -> PathBuf {
        let full = resolved(path);
        #[cfg(windows)]
        let full = windows::editor_path(&full).unwrap_or(full);
        full
    }
    pub fn read(path: &Path) -> Option<Self> {
        let resolved = Self::location(path);
        let revision = input_revision(&resolved)?;
        Some(Self {
            file: path.to_owned(),
            resolved,
            revision,
        })
    }
    pub fn published(file: &Path, revision: String) -> Self {
        Self {
            file: file.to_owned(),
            resolved: Self::location(file),
            revision,
        }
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
    published: Option<Stamp>,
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
                published: None,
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

// Recovery directories and parents of moved tabs may both be missing.
// Resolve the longest existing prefix so aliases keep the same base.
fn resolved(path: &Path) -> PathBuf {
    if let Ok(p) = path.canonicalize() {
        return p;
    }
    for dir in path.ancestors().skip(1) {
        if let Ok(base) = dir.canonicalize() {
            return base.join(path.strip_prefix(dir).expect("ancestor is a path prefix"));
        }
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
    #[cfg(any(windows, target_os = "macos"))]
    for dir in dest.ancestors() {
        ensure!(!same_name(dir, &root)?, "Reserved recovery directory");
    }
    Ok(())
}

#[cfg(windows)]
use crate::windows::same_name;

// With no inode left, compare the resolved names conservatively, including
// canonical equivalents and non-ASCII case pairs on macOS.
#[cfg(target_os = "macos")]
fn same_name(left: &Path, right: &Path) -> Result<bool> {
    use core_foundation::{
        base::{CFComparisonResult, TCFType},
        string::{CFString, CFStringCompare, kCFCompareCaseInsensitive, kCFCompareNonliteral},
    };
    let name = |p: &Path| {
        p.to_str()
            .map(CFString::new)
            .context("invalid macOS filename")
    };
    let (a, b) = (name(left)?, name(right)?);
    // SAFETY: CFString owns both references until the comparison returns.
    Ok(unsafe {
        CFStringCompare(
            a.as_concrete_TypeRef(),
            b.as_concrete_TypeRef(),
            kCFCompareCaseInsensitive | kCFCompareNonliteral,
        )
    } == CFComparisonResult::EqualTo)
}

fn aliases(left: &Path, right: &Path) -> Result<bool> {
    if left.try_exists()? && right.try_exists()? {
        return Ok(identity(left)? == identity(right)?);
    }
    let (left, right) = (resolved(left), resolved(right));
    #[cfg(any(windows, target_os = "macos"))]
    return same_name(&left, &right);
    #[cfg(not(any(windows, target_os = "macos")))]
    Ok(left == right)
}

fn tab_paths(tab: &Value) -> impl Iterator<Item = &Path> {
    ["filename", "original", "resolved"]
        .into_iter()
        .filter_map(|key| tab[key].as_str().map(Path::new))
        .filter(|p| p.is_absolute())
}

// Aseprite loads consecutive trailing numbers, retaining the first number's
// minimum width. Use the count captured on open, never rescan a changed folder.
fn sequence_members(tab: &Value) -> Result<impl Iterator<Item = PathBuf> + '_> {
    let first = Path::new(
        tab["original"]
            .as_str()
            .or_else(|| tab["filename"].as_str())
            .context("missing filename")?,
    );
    let stem = first
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    let prefix = stem.trim_end_matches(|c: char| c.is_ascii_digit());
    let width = stem.len() - prefix.len();
    let ext = first
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    let count = tab["sequenceFrames"].as_u64().unwrap_or(1);
    let (start, end) = if count > 1 && first.is_absolute() && width > 0 && !ext.is_empty() {
        let start = stem[prefix.len()..].parse::<u64>()?;
        (
            start,
            start
                .checked_add(count)
                .context("sequence number overflow")?,
        )
    } else {
        (0, 0)
    };
    Ok((start..end)
        .skip(1)
        .map(move |n| first.with_file_name(format!("{prefix}{n:0width$}.{ext}"))))
}

pub(crate) fn live_sprite_id(tabs: &Value, path: &Path) -> Result<Option<u64>> {
    let mut found = None;
    let current = if path.try_exists()? {
        Some(identity(path)?)
    } else {
        None
    };
    for tab in tabs.as_array().context("missing open documents")? {
        let Some(id) = tab["id"].as_u64() else {
            continue;
        };
        let mut matched = match (current, tab["revision"].as_str()) {
            (Some(actual), Some(rev)) => revision_identity(rev)? == actual,
            _ => false,
        };
        for name in tab_paths(tab) {
            matched = matched || aliases(name, path)?;
        }
        if matched {
            ensure!(
                found.is_none(),
                "Ambiguous open sprite. Choose a numeric sprite ID"
            );
            found = Some(id);
        } else {
            for member in sequence_members(tab)? {
                ensure!(
                    !aliases(&member, path)?,
                    "Open sequence member. Choose a sprite ID with sequence=true and a frame"
                );
            }
        }
    }
    Ok(found)
}

pub(crate) fn distinct(left: &Path, right: &Path) -> Result<()> {
    ensure!(
        !aliases(left, right)?,
        "Output paths must be distinct: {} and {}",
        left.display(),
        right.display()
    );
    Ok(())
}

impl Product {
    fn install(&mut self) -> Result<()> {
        let staged = Stamp::required(&self.src)?;
        ensure!(stamp(&self.dest)? == self.before, "File changed on disk");
        if self.backup.is_some() {
            fs::rename(&self.src, &self.dest)?;
        } else {
            fs::hard_link(&self.src, &self.dest)?;
        }
        // Rename and hard-link creation can change ctime. Record the exact
        // resulting stamp only after proving this is the file we staged.
        self.published = Some(staged.published(&self.dest)?);
        Ok(())
    }

    fn retain_backup(&mut self, message: &mut String) {
        if let Some(mut b) = self.backup.take() {
            b.disable_cleanup(true);
            message.push_str(&format!("; backup {}", b.path().display()));
        }
    }

    fn rollback(&mut self, message: &mut String) {
        let owns_file = self
            .published
            .as_ref()
            .is_some_and(|v| stamp(&self.dest).is_ok_and(|current| current.as_ref() == Some(v)));
        if !owns_file {
            message.push_str(&format!(
                "; rollback skipped, file changed or unavailable: {}",
                self.dest.display()
            ));
            self.retain_backup(message);
        } else if let Some(b) = self.backup.take() {
            if let Err(e) = b.persist(&self.dest) {
                message.push_str(&format!(
                    "; failed to restore {}: {}",
                    self.dest.display(),
                    e.error
                ));
                self.backup = Some(e.file);
                self.retain_backup(message);
            }
        } else if let Err(err) = fs::remove_file(&self.dest) {
            message.push_str(&format!(
                "; failed to remove {}: {err}",
                self.dest.display()
            ));
        }
    }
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
        let p = &mut products[i];
        if let Err(e) = p.install() {
            let mut message = format!("Failed to publish {}: {e}", p.dest.display());
            if p.before.is_some() && !stamp(&p.dest).is_ok_and(|v| v == p.before) {
                p.retain_backup(&mut message);
            }
            for old in products[..i].iter_mut().rev() {
                old.rollback(&mut message);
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
    protected_ids: std::collections::HashSet<Identity>,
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
            if name == "draw_reference" {
                let reference = Path::new(a["file"].as_str().context("missing reference image")?);
                w.source = Some(resolved(reference));
            }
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

    pub fn published_revision(&mut self, staged: &Stamp) -> Result<String> {
        let target = self.outputs.pop().context("missing document output")?;
        // Dropping a staging hard link changes ctime. Keep the directory lock.
        drop(target.stage);
        Ok(staged.published(&target.path)?.revision())
    }

    fn collect_open(&mut self, tabs: &Value, binding: Option<&Value>) -> Result<()> {
        for tab in tabs.as_array().context("missing open documents")? {
            let file = Path::new(tab["filename"].as_str().context("missing filename")?);
            let owner = binding.filter(|args| match &args["sprite"] {
                Value::Null => tab["active"] == true,
                Value::Number(_) => tab["id"] == args["sprite"],
                Value::String(s) => {
                    Path::new(s) == file || file.file_name().is_some_and(|f| f == s.as_str())
                }
                _ => false,
            });
            let original = tab["original"].as_str().map(Path::new);
            // The name may now refer to another file. Only a save to the
            // owner's source path gets the separate revision check in Lua.
            let saving_original = owner.and_then(|a| a["file"].as_str()).map(Path::new)
                == Some(original.unwrap_or(file));
            if !saving_original && let Some(revision) = tab["revision"].as_str() {
                self.protected_ids.insert(revision_identity(revision)?);
            }
            let canonical = tab["resolved"].as_str().map(Path::new);
            self.protected.extend(sequence_members(tab)?);
            for path in tab_paths(tab) {
                if let Some(args) = owner {
                    if let Some(dest) = args["file"].as_str().map(Path::new)
                        && dest != path
                        && !(saving_original && Some(path) == canonical)
                        && aliases(dest, path)?
                    {
                        anyhow::bail!("Output aliases an open sprite: {}", dest.display());
                    }
                } else {
                    self.protected.push(path.to_owned());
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
        if !self.protected_ids.is_empty() && dest.try_exists()? {
            ensure!(
                !self.protected_ids.contains(&identity(dest)?),
                "Output belongs to an open sprite: {}",
                dest.display()
            );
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

    pub fn verify(&self, name: &str, mut response: Value) -> Result<(Value, Option<Stamp>)> {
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
        // Check the actual output set first. A sequence may have no file at
        // the requested basename and must never be acknowledged as a document.
        let staged = if let Some(token) = response
            .as_object_mut()
            .and_then(|o| o.remove("pendingSave"))
        {
            ensure!(
                self.persistent
                    && !self.sequence
                    && products.len() == 1
                    && token == json!(products[0].src),
                "invalid save confirmation token"
            );
            Some(Stamp::required(&products[0].src)?)
        } else {
            None
        };
        publish(&mut products)?;
        Ok((response, staged))
    }
}

#[cfg(target_os = "macos")]
#[test]
fn missing_paths_keep_macos_filename_equivalence() -> Result<()> {
    let d = tempfile::tempdir()?;
    let join = |name: &str| d.path().join(name);
    assert!(aliases(
        &join("Résumé.png"),
        &join("Re\u{301}sume\u{301}.png")
    )?);
    assert!(aliases(&join("Ä.png"), &join("ä.PNG"))?);
    assert!(!aliases(&join("Résumé.png"), &join("resume.png"))?);
    assert!(outside_recovery(&join("ä/file.png"), &join("Ä")).is_err());
    Ok(())
}

#[test]
fn sequence_range_and_live_aliases_are_unambiguous() -> Result<()> {
    let d = tempfile::tempdir()?;
    let root = d.path().canonicalize()?;
    let first = root.join("art-099.png");
    let next = root.join("art-100.png");
    let other = root.join("alias.png");
    fs::write(&first, b"one")?;
    fs::hard_link(&first, &other)?;
    let tab = json!({"id":7,"filename":first,"sequenceFrames":3});
    let tabs = json!([tab]);
    assert_eq!(live_sprite_id(&tabs, &other)?, Some(7));
    let both = json!([tab,{"id":8,"filename":other}]);
    assert!(live_sprite_id(&both, &other).is_err());
    assert!(live_sprite_id(&tabs, &next).is_err());
    for n in [100, 101] {
        assert!(Writes::check_new_outputs(&tabs, &[&root.join(format!("art-{n}.png"))]).is_err());
    }
    Writes::check_new_outputs(&tabs, &[&root.join("art-102.png")])?;
    Writes::check_new_outputs(&json!([{"filename":first,"sequenceFrames":1}]), &[&next])?;
    Writes::check_new_outputs(
        &json!([{"filename":root.join("art-099.aseprite"),"frames":3}]),
        &[&root.join("art-100.aseprite")],
    )?;
    Ok(())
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
fn published_version_rejects_replacement_and_in_place_changes() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("doc.png");
    for i in 0..64 {
        let mut args = json!({"file":file});
        let mut writes = Writes::begin("save_sprite", &mut args, true, false)?;
        let stage = Path::new(args["_stage"]["file"].as_str().unwrap());
        fs::write(stage, b"editor")?;
        let (_, staged) =
            writes.verify("save_sprite", json!({"result":{}, "pendingSave":stage}))?;
        // Replace after the actual publish but before acknowledging the save.
        if i % 2 == 0 {
            let other = dir.path().join("other.png");
            fs::write(&other, b"extern")?;
            fs::rename(other, &file)?;
        } else {
            fs::write(&file, b"externally modified")?;
        }
        let error = writes.published_revision(&staged.unwrap()).unwrap_err();
        assert!(error.to_string().contains("changed on disk"));
        assert!(fs::read(&file)?.starts_with(b"extern"));
    }
    Ok(())
}

#[test]
fn hold_directory_lock_until_live_acknowledgement() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("doc.png");
    let mut args = json!({"file":file});
    let mut writes = Writes::begin("save_sprite", &mut args, true, false)?;
    fs::write(args["_stage"]["file"].as_str().unwrap(), b"pixels")?;
    let (_, staged) = writes.verify(
        "save_sprite",
        json!({"result":{},"pendingSave":args["_stage"]["file"]}),
    )?;
    assert_eq!(
        writes.published_revision(&staged.unwrap())?,
        input_revision(&file).unwrap()
    );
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
    // Neither the reserved directory nor the output's parent exists yet.
    let nested = link.join("recovery").join("new").join("draft.aseprite");
    assert!(outside_recovery(&nested, &recovery).is_err());
    outside_recovery(&link.join("recovery-copy/new/draft.aseprite"), &recovery)?;
    assert!(aliases(&nested, &recovery.join("new/draft.aseprite"))?);
    assert!(!recovery.exists());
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
        .verify(
            "save_sprite",
            json!({"expectedFiles":1,"pendingSave":args["_stage"]["file"]}),
        )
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
fn rollback_never_claims_external_edits() -> Result<()> {
    let dir = tempfile::tempdir()?;
    for i in 0..64 {
        let dest = dir.path().join(format!("frame-{i}"));
        let src = dir.path().join(format!("render-{i}"));
        fs::write(&src, b"ours")?;
        let backup = if i % 2 == 0 {
            fs::write(&dest, b"previous")?;
            let b = tempfile::NamedTempFile::new_in(dir.path())?;
            fs::copy(&dest, b.path())?;
            Some(b)
        } else {
            None
        };
        let previous = backup.as_ref().map(|b| b.path().to_owned());
        let mut p = Product {
            before: stamp(&dest)?,
            src,
            dest,
            backup,
            published: None,
        };
        p.install()?;
        if i % 4 < 2 {
            let external = dir.path().join("external");
            fs::write(&external, b"theirs")?;
            fs::rename(external, &p.dest)?;
        } else {
            fs::write(&p.dest, b"theirs")?;
        }
        let mut error = String::new();
        p.rollback(&mut error);
        assert!(error.contains("rollback skipped") && error.contains(&format!("frame-{i}")));
        assert_eq!(fs::read(&p.dest)?, b"theirs");
        if let Some(path) = previous {
            assert!(error.contains(&path.display().to_string()));
            assert_eq!(fs::read(path)?, b"previous");
        }
    }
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
        published: None,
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
