use super::*;
use std::{collections::HashSet, fmt::Write};

// The manifest and every dependency become visible as a unit. A racing writer
// may even have created an empty directory, which fs::rename can replace.
fn publish_dir(stage: tempfile::TempDir, dest: &Path) -> Result<()> {
    #[cfg(any(target_os = "macos", target_os = "linux"))]
    {
        use std::{ffi::CString, os::unix::ffi::OsStrExt};
        let from = CString::new(stage.path().as_os_str().as_bytes())?;
        let to = CString::new(dest.as_os_str().as_bytes())?;
        // SAFETY: both NUL-terminated paths live through the synchronous syscall.
        let status = unsafe {
            #[cfg(target_os = "macos")]
            {
                libc::renamex_np(from.as_ptr(), to.as_ptr(), libc::RENAME_EXCL)
            }
            #[cfg(target_os = "linux")]
            {
                libc::renameat2(
                    libc::AT_FDCWD,
                    from.as_ptr(),
                    libc::AT_FDCWD,
                    to.as_ptr(),
                    libc::RENAME_NOREPLACE,
                )
            }
        };
        if status != 0 {
            return Err(std::io::Error::last_os_error().into());
        }
    }
    #[cfg(windows)]
    crate::windows::rename_exclusive(stage.path(), dest)?;
    #[cfg(not(any(windows, target_os = "macos", target_os = "linux")))]
    {
        return Err(anyhow::anyhow!(
            "Exclusive directory publication unsupported on this platform"
        ));
    }
    let _ = stage.keep();
    Ok(())
}

impl Editor {
    pub(crate) async fn export_pack(&self, mode: &str, a: &Value) -> Result<Reply> {
        let dest = Path::new(a["file"].as_str().context("missing pack directory")?);
        ensure!(dest.file_name().is_some(), "choose a new directory");
        new_file(dest)?;
        self.check_new_outputs(mode, &[dest]).await?;
        ensure!(
            a["pivot"].is_null() || a["pivotAnchor"].is_null(),
            "choose pivot or pivotAnchor"
        );
        let engine = a["engine"].as_str().unwrap_or("generic");
        let stage = stage_for(dest)?;
        #[cfg(windows)]
        make_private(stage.path())?;
        let mut inputs = vec![(mode, &a["sprite"])];
        if let Some(files) = a["additionalFiles"].as_array() {
            for file in files {
                ensure!(
                    Path::new(file.as_str().context("invalid sprite path")?).is_file(),
                    "missing additional sprite {file}"
                );
                inputs.push(("batch", file));
            }
        }
        let mut assets = Vec::new();
        for (index, (backend, sprite)) in inputs.into_iter().enumerate() {
            let id = format!("sprite_{index:02}");
            let image = format!("{id}.png");
            let descriptor = format!("{id}.json");
            let png = stage.path().join(&image);
            let mut request = json!({});
            if engine == "unity" {
                // The headless Unity 6 verifier supports textures up to 8192 per axis.
                request["atlasLimit"] = json!(8192);
            }
            if !sprite.is_null() {
                request["sprite"] = sprite.clone();
            }
            if let Some(columns) = a.get("columns") {
                request["columns"] = columns.clone();
            }
            let (tracks, seq, size) = self.render_atlas(backend, &request, &png).await?;
            let doc = tracks.descriptor(&seq, &png, a, size)?;
            let mut names = HashSet::new();
            for clip in doc["clips"].as_array().context("missing clips")? {
                let name = clip["name"].as_str().context("missing clip name")?;
                ensure!(
                    !name.trim().is_empty() && names.insert(name),
                    "empty or duplicate clip name {name:?}"
                );
            }
            let mut asset = json!({"id":id,"image":image,"descriptor":descriptor});
            if engine == "godot" {
                let scene = format!("{id}.tscn");
                fs::write(stage.path().join(&scene), godot_scene(&doc, &image)?)?;
                asset["scene"] = json!(scene);
            }
            fs::write(
                stage.path().join(descriptor),
                serde_json::to_vec_pretty(&doc)?,
            )?;
            assets.push(asset);
        }
        let mut manifest = json!({"schemaVersion":1,"engine":engine,"assets":assets});
        if engine == "unity" {
            let importer = "AsepritePackImporter.cs.txt";
            fs::write(
                stage.path().join(importer),
                include_str!("../../engines/AsepritePackImporter.cs"),
            )?;
            manifest["importer"] = json!(importer);
        }
        fs::write(
            stage.path().join("manifest.json"),
            serde_json::to_vec_pretty(&manifest)?,
        )?;
        let mut paths = vec![dest.to_owned()];
        for f in fs::read_dir(stage.path())? {
            let entry = f?;
            make_private(&entry.path())?;
            paths.push(dest.join(entry.file_name()));
        }
        self.check_new_outputs(
            mode,
            &paths.iter().map(PathBuf::as_path).collect::<Vec<_>>(),
        )
        .await?;
        publish_dir(stage, dest)?;
        Ok(text(
            json!({"manifest":dest.join("manifest.json"),"count":assets.len(),"engine":engine}),
        ))
    }
}

fn godot_scene(doc: &Value, image: &str) -> Result<String> {
    let mut out = format!(
        r#"[gd_scene format=3]

[ext_resource type="Texture2D" path="{image}" id="1_atlas"]
"#
    );
    let mut library = Vec::new();
    for (i, clip) in doc["clips"]
        .as_array()
        .context("missing clips")?
        .iter()
        .enumerate()
    {
        let name = clip["name"].as_str().context("missing clip name")?;
        ensure!(
            !name.contains(['/', ':', ',', '[', ']', '\\', '"'])
                && !name.chars().any(char::is_control)
                && name != "RESET",
            "invalid Godot animation name {name:?}"
        );
        let cells = clip["cells"].as_array().context("missing cells")?;
        let times = clip["startMs"].as_array().context("missing times")?;
        let mut regions = Vec::new();
        let mut offsets = Vec::new();
        for cell in cells {
            let f = &doc["frames"][cell.as_u64().context("invalid cell")? as usize];
            let r = &f["frame"];
            regions.push(format!(
                "Rect2({}, {}, {}, {})",
                r["x"], r["y"], r["w"], r["h"]
            ));
            let coord = |axis: &str, dim: &str| -> Result<f64> {
                Ok(-f["pivot"][axis].as_f64().context("invalid pivot")?
                    * r[dim].as_f64().context("invalid dimension")?)
            };
            offsets.push(format!(
                "Vector2({}, {})",
                coord("x", "w")?,
                coord("y", "h")?
            ));
        }
        let ms = |v: &Value| v.as_f64().context("invalid clip time").map(|n| n / 1000.0);
        let starts = times
            .iter()
            .map(|t| ms(t).map(|v| v.to_string()))
            .collect::<Result<Vec<_>>>()?
            .join(", ");
        let transitions = vec!["1"; cells.len()].join(", ");
        let seconds = ms(&clip["durationMs"])?;
        let looping = u8::from(clip["repeats"] == 0);
        writeln!(
            out,
            "\n[sub_resource type=\"Animation\" id=\"anim_{i}\"]\nlength = {seconds}\nloop_mode = {looping}"
        )?;
        for (j, (prop, values)) in [("region_rect", regions), ("offset", offsets)]
            .into_iter()
            .enumerate()
        {
            let values = values.join(", ");
            writeln!(
                out,
                r#"tracks/{j}/type = "value"
tracks/{j}/path = NodePath("Sprite2D:{prop}")
tracks/{j}/interp = 0
tracks/{j}/keys = {{
"times": PackedFloat32Array({starts}),
"transitions": PackedFloat32Array({transitions}),
"update": 1,
"values": [{values}]
}}"#
            )?;
        }
        library.push(format!("&\"{name}\": SubResource(\"anim_{i}\")"));
    }
    writeln!(
        out,
        r#"
[sub_resource type="AnimationLibrary" id="clips"]
_data = {{{}}}

[node name="Actor" type="Node2D"]

[node name="Sprite2D" type="Sprite2D" parent="."]
texture_filter = 1
texture = ExtResource("1_atlas")
centered = false
region_enabled = true

[node name="AnimationPlayer" type="AnimationPlayer" parent="."]
libraries = {{&"": SubResource("clips")}}"#,
        library.join(",\n")
    )?;
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn publish_pack_once_and_preserve_existing_contents() -> Result<()> {
        let root = tempfile::tempdir()?;
        let dest = root.path().join("动画 pack");
        let stage = stage_for(&dest)?;
        fs::write(stage.path().join("manifest.json"), b"original")?;
        publish_dir(stage, &dest)?;

        let next = stage_for(&dest)?;
        fs::write(next.path().join("manifest.json"), b"replacement")?;
        assert!(publish_dir(next, &dest).is_err());
        assert_eq!(fs::read(dest.join("manifest.json"))?, b"original");

        let file = root.path().join("art");
        fs::write(&file, b"existing")?;
        assert!(publish_dir(stage_for(&file)?, &file).is_err());
        assert_eq!(fs::read(file)?, b"existing");
        Ok(())
    }

    #[test]
    fn never_replace_concurrent_pack() -> Result<()> {
        let root = tempfile::tempdir()?;
        let dest = root.path().join("art");
        let stage = stage_for(&dest)?;
        let tmp = stage.path().to_owned();
        fs::write(tmp.join("manifest.json"), b"new")?;
        fs::create_dir(&dest)?;
        assert!(publish_dir(stage, &dest).is_err());
        assert!(!tmp.exists() && dest.is_dir() && !dest.join("manifest.json").exists());
        Ok(())
    }
}
