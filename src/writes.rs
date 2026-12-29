// Aseprite can report success even when the filesystem rejected the write.
// Check the actual products before acknowledging a save or closing a tab.
use super::*;
use std::{
    fs::File,
    io::ErrorKind,
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
};

#[derive(PartialEq)]
struct Stamp {
    inode: u64,
    bytes: u64,
    modified: std::time::SystemTime,
}

struct Target {
    path: PathBuf,
    sequence: bool,
    before: HashMap<PathBuf, Stamp>,
}

impl Target {
    fn scan(&self) -> Result<HashMap<PathBuf, Stamp>> {
        let mut files = HashMap::new();
        let mut record = |path: PathBuf| -> Result<()> {
            match path.metadata() {
                Ok(m) if m.is_file() => {
                    files.insert(
                        path,
                        Stamp {
                            inode: m.ino(),
                            bytes: m.len(),
                            modified: m.modified()?,
                        },
                    );
                }
                Ok(_) => anyhow::bail!("invalid output file: {}", path.display()),
                Err(e) if e.kind() == ErrorKind::NotFound => (),
                Err(e) => return Err(e.into()),
            }
            Ok(())
        };
        record(self.path.clone())?;
        if self.sequence {
            let parent = self.path.parent().context("missing output directory")?;
            let entries = match parent.read_dir() {
                Ok(entries) => entries,
                Err(e) if e.kind() == ErrorKind::NotFound => return Ok(files),
                Err(e) => return Err(e.into()),
            };
            let title = self
                .path
                .file_stem()
                .and_then(|v| v.to_str())
                .context("invalid output name")?;
            let (prefix, template) = match title.split_once('{') {
                Some((p, _)) => (p, true),
                None => (title.trim_end_matches(|c: char| c.is_ascii_digit()), false),
            };
            for entry in entries {
                let entry = entry?;
                let path = entry.path();
                if path.extension() == self.path.extension()
                    && let Some(suffix) = path
                        .file_stem()
                        .and_then(|v| v.to_str())
                        .and_then(|v| v.strip_prefix(prefix))
                    && (template
                        || (!suffix.is_empty() && suffix.bytes().all(|b| b.is_ascii_digit())))
                    && entry.file_type()?.is_file()
                {
                    record(path)?;
                }
            }
        }
        Ok(files)
    }

    fn changed(&self) -> Result<Vec<PathBuf>> {
        let mut files = Vec::new();
        for (p, stamp) in self.scan()? {
            if self.before.get(&p) != Some(&stamp) {
                ensure!(stamp.bytes > 0, "empty output: {}", p.display());
                if output::native(&p) {
                    output::check_native(&p)?;
                }
                files.push(p);
            }
        }
        ensure!(
            !files.is_empty(),
            "Save failed: no new or updated output for {}",
            self.path.display()
        );
        files.sort();
        Ok(files)
    }
}

pub struct Writes {
    outputs: Vec<Target>,
    writeback: Option<Target>,
    locks: HashMap<(u64, u64), File>,
}

impl Writes {
    fn target(&mut self, path: &str, sequence: bool) -> Result<Target> {
        let path = Path::new(path);
        let mut target = Target {
            path: path.into(),
            sequence: sequence && !output::native(path),
            before: HashMap::new(),
        };
        // Lock the directory rather than the file inode: the editor may
        // replace the inode during a save. Never wait while holding a lock.
        let mut dir = path.parent().context("invalid output path")?;
        while !dir.try_exists()? {
            dir = dir.parent().context("missing output directory")?;
        }
        let f = File::open(dir)?;
        let meta = f.metadata()?;
        ensure!(meta.is_dir(), "invalid output directory: {}", dir.display());
        if let std::collections::hash_map::Entry::Vacant(entry) =
            self.locks.entry((meta.dev(), meta.ino()))
        {
            f.try_lock()
                .with_context(|| format!("output directory busy: {}", dir.display()))?;
            entry.insert(f);
        }
        target.before = target.scan()?;
        Ok(target)
    }

    pub fn begin(name: &str, a: &Value, may_write_back: bool) -> Result<Self> {
        let mut w = Self {
            outputs: Vec::new(),
            writeback: None,
            locks: HashMap::new(),
        };
        let fields: &[&str] = match name {
            "export_sprite_sheet" => &["textureFilename", "dataFilename"],
            "import_sprite_sheet" => &["saveAs"],
            "save_sprite" | "new_sprite" | "duplicate_sprite" | "export" | "save_palette" => {
                &["file"]
            }
            "clipboard" if a["action"] == "get_image" => &["out"],
            "select" if a["action"] == "save" => &["file"],
            _ => &[],
        };
        for k in fields {
            let field = if name == "export" && a["filenameFormat"].is_string() {
                "filenameFormat"
            } else {
                *k
            };
            if let Some(p) = a[field].as_str() {
                let target = w.target(
                    p,
                    matches!(
                        name,
                        "save_sprite"
                            | "new_sprite"
                            | "duplicate_sprite"
                            | "export"
                            | "import_sprite_sheet"
                    ),
                )?;
                w.outputs.push(target);
            }
        }
        if may_write_back
            && fields.is_empty()
            && a["save"] != false
            && let Some(p) = a["filename"].as_str().or_else(|| a["sprite"].as_str())
            && Path::new(p).is_absolute()
        {
            w.writeback = Some(w.target(p, true)?);
        }
        Ok(w)
    }

    pub fn verify(&self, name: &str, mut response: Value) -> Result<Value> {
        for target in &self.outputs {
            let files = target.changed()?;
            if matches!(name, "save_sprite" | "export") {
                response["result"]["files"] = json!(files);
            }
        }
        if let Some(saved) = response["saved"].as_array() {
            for p in saved {
                let path = Path::new(p.as_str().context("invalid saved path")?);
                if let Some(t) = &self.writeback
                    && t.path == path
                {
                    t.changed()?;
                } else {
                    ensure!(
                        path.is_file() && path.metadata()?.len() > 0,
                        "missing saved file: {}",
                        path.display()
                    );
                }
            }
        }
        Ok(response)
    }
}

#[test]
fn verify_write_not_just_presence() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("out.aseprite");
    std::fs::write(&file, b"old")?;
    let w = Writes::begin("save_sprite", &json!({"file":file}), true)?;
    let verify = || w.verify("save_sprite", json!({"result":{"saved":file}}));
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
