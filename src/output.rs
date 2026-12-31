mod pack;
use super::*;
use frames::{Point, Sequence};
use serde::Deserialize;
use std::{
    fs,
    io::Read,
    path::{Path, PathBuf},
};

#[cfg(windows)]
pub(crate) use crate::windows::make_private;
#[cfg(unix)]
pub(crate) fn make_private(path: &Path) -> Result<()> {
    use std::os::unix::fs::PermissionsExt;
    Ok(fs::set_permissions(
        path,
        fs::Permissions::from_mode(0o600),
    )?)
}
pub(crate) fn new_file(path: &Path) -> Result<()> {
    #[cfg(windows)]
    windows::check_path(path)?;
    match path.symlink_metadata() {
        Ok(_) => anyhow::bail!("file already exists: {}", path.display()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e.into()),
    }
}
pub(crate) fn native(path: &Path) -> bool {
    path.extension()
        .is_some_and(|s| s.eq_ignore_ascii_case("aseprite") || s.eq_ignore_ascii_case("ase"))
}
pub(crate) fn check_native(path: &Path) -> Result<()> {
    let info = fs::metadata(path)?;
    ensure!(info.is_file(), "expected a regular snapshot file");
    let mut header = [0; 128];
    ensure!(
        info.len() >= header.len() as u64,
        "invalid or incomplete native sprite header"
    );
    fs::File::open(path)?.read_exact(&mut header)?;
    ensure!(
        header[4..6] == [0xe0, 0xa5]
            && u64::from(u32::from_le_bytes(header[..4].try_into()?)) == info.len(),
        "invalid or incomplete native sprite"
    );
    Ok(())
}
fn stage_for(file: &Path) -> Result<tempfile::TempDir> {
    Ok(tempfile::tempdir_in(
        file.parent().context("missing output directory")?,
    )?)
}
impl Editor {
    pub async fn snapshot(&self, mode: &str, mut args: Value) -> Result<Reply> {
        let review = args["action"] == "review";
        if review {
            ensure!(mode == "session", "draft review requires backend=session");
            args["file"] = json!(self.session.lock().await.review_file()?);
            args["action"] = json!("compare");
        }
        let file = PathBuf::from(args["file"].as_str().context("missing snapshot file")?);
        ensure!(native(&file), "expected a .aseprite or .ase snapshot");
        let action = args["action"].as_str().context("missing action")?;
        let out = if action == "restore" {
            let out = PathBuf::from(args["out"].as_str().context("restore requires out")?);
            ensure!(
                native(&out) && args["sprite"].is_null(),
                "restore requires a new native out path and no sprite"
            );
            Some(out)
        } else {
            ensure!(args["out"].is_null(), "out is only for restore");
            (action == "create").then(|| file.clone())
        };
        let dir = if let Some(dest) = &out {
            new_file(dest)?;
            stage_for(dest)?
        } else {
            tempfile::tempdir()?
        };
        // A private path prevents resolving the on-disk snapshot to an unsaved live tab.
        let stage = dir.path().join("copy.aseprite");
        if action != "create" {
            check_native(&file)?;
            fs::copy(&file, &stage)?;
        }
        args["file"] = json!(stage);
        let mut meta = self.invoke("snapshot", mode, &args, true).await?["result"].take();
        ensure!(meta.is_object(), "missing snapshot result");
        if let Some(dest) = out {
            check_native(&stage)?;
            self.check_new_outputs(mode, &[&dest]).await?;
            make_private(&stage)?;
            fs::hard_link(&stage, &dest)?;
            meta["savedTo"] = json!(dest);
        }
        meta["file"] = json!(file);
        if review {
            meta["reviewId"] = json!(self.session.lock().await.issue_review()?);
        }
        Ok(text(meta))
    }
    async fn render_atlas(
        &self,
        mode: &str,
        a: &Value,
        out: &Path,
    ) -> Result<(Tracks, Sequence, (u32, u32))> {
        let mut req = json!({"atlas":true,"out":out});
        for k in ["sprite", "columns", "tag", "atlasLimit"] {
            if let Some(v) = a.get(k) {
                req[k] = v.clone()
            }
        }
        let mut result = self.invoke("inspect_frames", mode, &req, true).await?["result"].take();
        let tracks: Tracks = serde_json::from_value(result["tracks"].take())?;
        let seq: Sequence = serde_json::from_value(result)?;
        let size = seq.check(out)?;
        Ok((tracks, seq, size))
    }
    pub async fn export_unreal(&self, mode: &str, a: &Value) -> Result<Reply> {
        let file = Path::new(a["file"].as_str().context("missing atlas file")?);
        ensure!(
            file.extension()
                .is_some_and(|s| s.eq_ignore_ascii_case("png")),
            "file must name a new PNG atlas"
        );
        ensure!(
            a["pivot"].is_null() || a["pivotAnchor"].is_null(),
            "choose pivot or pivotAnchor"
        );
        let desc = file.with_extension("paper2dsprites");
        new_file(file)?;
        new_file(&desc)?;
        let dir = stage_for(file)?;
        let out = dir.path().join("atlas.png");
        let data = dir.path().join("atlas.json");
        let (tracks, seq, size) = self.render_atlas(mode, a, &out).await?;
        let mut summary = json!({"file":file,"descriptor":desc,"frameCount":seq.frames.len(),"eventCount":tracks.events.len(),"anchorCount":tracks.anchors.len(),"clipCount":tracks.clips.len().max(1)});
        let mut doc = tracks.descriptor(&seq, file, a, size)?;
        fs::write(&data, serde_json::to_vec_pretty(&doc)?)?;
        summary["meta"] = doc["meta"].take();
        self.check_new_outputs(mode, &[file, &desc]).await?;
        publish(&out, &data, file, &desc)?;
        Ok(text(summary))
    }
}
#[derive(Deserialize)]
struct Tracks {
    anchors: Vec<Anchor>,
    events: Vec<Event>,
    clips: Vec<Clip>,
}
#[derive(Deserialize)]
struct Anchor {
    frame: u32,
    name: String,
    x: i64,
    y: i64,
}
#[derive(Deserialize)]
struct Event {
    frame: u32,
    name: String,
    payload: Option<String>,
}
#[derive(Deserialize)]
struct Clip {
    name: String,
    direction: String,
    repeats: u32,
    cells: Vec<usize>,
}
impl Tracks {
    fn descriptor(
        mut self,
        s: &Sequence,
        file: &Path,
        a: &Value,
        size: (u32, u32),
    ) -> Result<Value> {
        let n = s.frames.len();
        ensure!(
            s.frames[0] > 0
                && s.frames
                    .iter()
                    .enumerate()
                    .all(|(i, f)| f.checked_sub(s.frames[0]) == Some(i as u32))
                && !s.durations_ms.contains(&0),
            "invalid source frame sequence"
        );
        let mut anchors = vec![HashMap::new(); n];
        let mut events = vec![Vec::new(); n];
        let index = |frame: u32| {
            frame
                .checked_sub(s.frames[0])
                .map(|v| v as usize)
                .filter(|&i| i < n)
                .context("marker outside atlas")
        };
        for p in self.anchors {
            let previous = anchors[index(p.frame)?].insert(
                p.name,
                Point {
                    x: p.x as f64,
                    y: p.y as f64,
                },
            );
            ensure!(previous.is_none(), "duplicate anchor at frame {}", p.frame);
        }
        let mut cues = std::collections::HashSet::new();
        for ev in &self.events {
            ensure!(
                cues.insert((ev.frame, &ev.name)),
                "duplicate event at frame {}",
                ev.frame
            );
            let mut cue = json!({"name":ev.name});
            if let Some(payload) = &ev.payload {
                cue["payload"] = json!(payload)
            }
            events[index(ev.frame)?].push(cue);
        }
        if self.clips.is_empty() {
            self.clips.push(Clip {
                name: "default".into(),
                direction: "forward".into(),
                repeats: 0,
                cells: (0..n).collect(),
            });
        }
        let mut clips = Vec::new();
        for c in self.clips {
            let mut elapsed = 0u64;
            let mut starts = Vec::new();
            for &cell in &c.cells {
                starts.push(elapsed);
                elapsed += u64::from(*s.durations_ms.get(cell).context("invalid clip cell")?);
            }
            clips.push(json!({"name":c.name,"direction":c.direction,"repeats":c.repeats,"cells":c.cells,"startMs":starts,"durationMs":elapsed}));
        }
        let (w, h) = (s.width, s.height);
        let fixed = if a["pivot"].is_null() {
            Point {
                x: w as f64 / 2.,
                y: h as f64 / 2.,
            }
        } else {
            serde_json::from_value(a["pivot"].clone())?
        };
        let stem = file
            .file_stem()
            .context("missing atlas name")?
            .to_string_lossy();
        let mut frames = Vec::new();
        let mut elapsed = 0u64;
        for (i, &frame) in s.frames.iter().enumerate() {
            let p = match a["pivotAnchor"].as_str() {
                None => fixed,
                Some(name) => *anchors[i]
                    .get(name)
                    .with_context(|| format!("missing pivot anchor {name:?} at frame {frame}"))?,
            };
            ensure!(
                (0.0..=w as f64).contains(&p.x) && (0.0..=h as f64).contains(&p.y),
                "pivot outside canvas at frame {frame}"
            );
            frames.push(json!({"filename":format!("{stem}_{frame:04}"),
            "frame":{"x":i as u32%s.columns*w,"y":i as u32/s.columns*h,"w":w,"h":h},
            "rotated":false,"trimmed":false,"pivot":{"x":p.x/w as f64,"y":p.y/h as f64},
            "sourceFrame":frame,"cell":i,"startMs":elapsed,"durationMs":s.durations_ms[i],
            "anchors":anchors[i],"events":events[i]}));
            elapsed += u64::from(s.durations_ms[i]);
        }
        Ok(
            json!({"frames":frames,"clips":clips,"meta":{"app":env!("CARGO_PKG_NAME"),"image":file.file_name().context("invalid PNG name")?.to_string_lossy(),
        "format":"RGBA8888","scale":"1","size":{"w":size.0,"h":size.1},"columns":s.columns,"rows":size.1/h,
        "frameWidth":w,"frameHeight":h,"durationMs":elapsed,"schemaVersion":1}}),
        )
    }
}

// The descriptor is the publication point. Never overwrite a concurrent
// export, and undo the PNG link only if it still points to our staged file.
fn publish(png: &Path, data: &Path, file: &Path, desc: &Path) -> Result<()> {
    for p in [png, data] {
        make_private(p)?;
    }
    let orig = writes::identity(png)?;
    fs::hard_link(png, file)?;
    if let Err(err) = fs::hard_link(data, desc) {
        if let Ok(m) = file.symlink_metadata()
            && m.is_file()
            && writes::identity(file)? == orig
        {
            fs::remove_file(file)
                .with_context(|| format!("failed to roll back PNG after {err}"))?;
        }
        return Err(err.into());
    }
    Ok(())
}
#[test]
fn reject_ambiguous_atlas_markers() {
    let seq: Sequence = serde_json::from_value(json!({
        "filename":"test.png","width":8,"height":8,"columns":1,
        "frames":[3],"durationsMs":[100],"markers":[null],"outside":[false]
    }))
    .unwrap();
    let anchor = json!({"frame":3,"name":"step","x":1,"y":2});
    let event = json!({"frame":3,"name":"step"});
    for (field, marker, message) in [
        ("anchors", anchor, "duplicate anchor"),
        ("events", event, "duplicate event"),
    ] {
        let mut data = json!({"anchors":[],"events":[],"clips":[]});
        data[field] = json!([marker, marker]);
        let tracks: Tracks = serde_json::from_value(data).unwrap();
        let error = tracks
            .descriptor(&seq, Path::new("test.png"), &json!({}), (8, 8))
            .unwrap_err();
        assert!(error.to_string().contains(message));
    }
}

#[test]
fn collision() {
    let tmp = tempfile::tempdir().unwrap();
    let p = |s: &str| tmp.path().join(s);
    fs::write(p("src"), "png").unwrap();
    fs::write(p("meta"), "data").unwrap();
    fs::write(p("desc"), "user").unwrap();
    let run = || publish(&p("src"), &p("meta"), &p("file"), &p("desc"));
    assert!(run().is_err());
    assert!(!p("file").exists());
    assert_eq!(fs::read(p("desc")).unwrap(), b"user");
    fs::remove_file(p("desc")).unwrap();
    run().unwrap();
    assert_eq!(fs::read(p("file")).unwrap(), b"png");
    assert_eq!(fs::read(p("desc")).unwrap(), b"data");
}
