// Aseprite can report success even when the filesystem rejected the write.
// Render sequences and sheets privately, then publish only complete sets.
use super::*;
use std::{
    fs::{self, File},
    io::ErrorKind,
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
};

#[derive(PartialEq)]
struct Stamp {
    dev: u64,
    inode: u64,
    bytes: u64,
    modified: std::time::SystemTime,
}
fn stamp(path: &Path) -> Result<Option<Stamp>> {
    match path.symlink_metadata() {
        Ok(m) => {
            ensure!(m.is_file(), "invalid output file: {}", path.display());
            Ok(Some(Stamp {
                dev: m.dev(),
                inode: m.ino(),
                bytes: m.len(),
                modified: m.modified()?,
            }))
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
    stage: Option<tempfile::TempDir>,
}

struct Product {
    src: PathBuf,
    dest: PathBuf,
    backup: Option<tempfile::NamedTempFile>,
}

impl Target {
    fn products(&self, expected: Option<u64>) -> Result<Vec<Product>> {
        let Some(dir) = &self.stage else {
            validate(&self.path, self.before.as_ref())?;
            return Ok(vec![]);
        };
        let mut products = Vec::new();
        for entry in dir.path().read_dir()? {
            let entry = entry?;
            let src = entry.path();
            validate(&src, None)?;
            let dest = self.path.with_file_name(entry.file_name());
            stamp(&dest)?;
            products.push(Product {
                src,
                dest,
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
        products.sort_by(|l, r| l.dest.cmp(&r.dest));
        Ok(products)
    }
}

fn distinct(left: &Path, right: &Path) -> Result<()> {
    let alias = match (stamp(left)?, stamp(right)?) {
        (Some(l), Some(r)) => (l.dev, l.inode) == (r.dev, r.inode),
        _ => {
            left == right
                || (cfg!(target_os = "macos") && left.as_os_str().eq_ignore_ascii_case(right))
        }
    };
    ensure!(
        !alias,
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
        if stamp(&p.dest)?.is_some() {
            let backup = tempfile::NamedTempFile::new_in(
                p.dest.parent().context("missing output directory")?,
            )?;
            fs::copy(&p.dest, backup.path())?;
            fs::set_permissions(&p.src, backup.as_file().metadata()?.permissions())?;
            p.backup = Some(backup);
        }
    }
    for i in 0..products.len() {
        let p = &products[i];
        let write = if p.backup.is_some() {
            fs::rename(&p.src, &p.dest)
        } else {
            fs::hard_link(&p.src, &p.dest)
        };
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

#[derive(Default)]
pub struct Writes {
    outputs: Vec<Target>,
    writeback: Option<Target>,
    locks: HashMap<(u64, u64), File>,
}
impl Writes {
    fn target(&mut self, path: &Path, staged: bool) -> Result<Target> {
        let dir = path.parent().context("invalid output path")?;
        fs::create_dir_all(dir)
            .with_context(|| format!("invalid output directory: {}", dir.display()))?;
        let dir = dir.canonicalize()?;
        let file = File::open(&dir)?;
        let meta = file.metadata()?;
        ensure!(meta.is_dir(), "invalid output directory: {}", dir.display());
        if let std::collections::hash_map::Entry::Vacant(e) =
            self.locks.entry((meta.dev(), meta.ino()))
        {
            file.try_lock()
                .with_context(|| format!("output directory busy: {}", dir.display()))?;
            e.insert(file);
        }
        let path = dir.join(path.file_name().context("invalid output name")?);
        let before = stamp(&path)?;
        let stage = staged.then(|| tempfile::tempdir_in(&dir)).transpose()?;
        Ok(Target {
            path,
            before,
            stage,
        })
    }

    pub fn begin(name: &str, a: &mut Value, live: bool, read_only: bool) -> Result<Self> {
        let mut w = Self::default();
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
        for &field in fields {
            if let Some(p) = a[field].as_str() {
                let path = Path::new(p);
                let staged = matches!(name, "export" | "export_sprite_sheet")
                    || (matches!(
                        name,
                        "save_sprite" | "new_sprite" | "duplicate_sprite" | "import_sprite_sheet"
                    ) && (live || !output::native(path)));
                let target = w.target(path, staged)?;
                if let Some(first) = w.outputs.first() {
                    distinct(&first.path, &target.path)?;
                }
                if let Some(d) = &target.stage {
                    a["_stage"][field] = json!(
                        d.path()
                            .join(target.path.file_name().context("missing output name")?)
                    );
                }
                w.outputs.push(target);
            }
        }
        if !live
            && !read_only
            && fields.is_empty()
            && a["save"] != false
            && let Some(p) = a["filename"].as_str().or_else(|| a["sprite"].as_str())
            && Path::new(p).is_absolute()
        {
            let path = Path::new(p);
            let target = w.target(path, !output::native(path))?;
            if let Some(d) = &target.stage {
                a["_stage"]["writeback"] = json!(
                    d.path()
                        .join(target.path.file_name().context("missing output name")?)
                );
            }
            w.writeback = Some(target);
        }
        Ok(w)
    }

    pub fn verify(&self, name: &str, mut response: Value) -> Result<Value> {
        let expected = response
            .as_object_mut()
            .and_then(|o| o.remove("expectedFiles"))
            .and_then(|v| v.as_u64());
        let mut products = Vec::new();
        for target in &self.outputs {
            let items = target.products(if name == "export_sprite_sheet" {
                Some(1)
            } else {
                expected
            })?;
            if name == "export_sprite_sheet" {
                ensure!(
                    items.first().is_some_and(|p| p.dest == target.path),
                    "Unexpected sheet output for {}",
                    target.path.display()
                );
            }
            if matches!(name, "save_sprite" | "export") {
                response["result"]["files"] = if target.stage.is_some() {
                    json!(items.iter().map(|p| &p.dest).collect::<Vec<_>>())
                } else {
                    json!([target.path])
                };
            }
            products.extend(items);
        }
        if let Some(saved) = response["saved"].as_array() {
            for p in saved {
                let path = Path::new(p.as_str().context("invalid saved path")?);
                if let Some(t) = &self.writeback
                    && path.file_name() == t.path.file_name()
                    && path.parent().context("missing directory")?.canonicalize()?
                        == t.path.parent().context("missing target directory")?
                {
                    products.extend(t.products(expected)?);
                } else {
                    validate(path, None)?;
                }
            }
        }
        publish(&mut products)?;
        Ok(response)
    }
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
        backup: None,
    });
    fs::write(&products[0].dest, b"original")?;
    fs::write(&products[0].src, b"overwrite")?;
    fs::write(&products[1].src, b"create")?;
    let err = publish(&mut products).unwrap_err();
    assert!(err.to_string().contains("Failed to publish"));
    assert_eq!(fs::read(&products[0].dest)?, b"original");
    assert!(!products[1].dest.exists());
    assert!(!products[2].dest.exists());
    Ok(())
}

#[test]
fn verify_write_not_just_presence() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("out.aseprite");
    std::fs::write(&file, b"old")?;
    let w = Writes::begin("save_sprite", &mut json!({"file":file}), false, false)?;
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
