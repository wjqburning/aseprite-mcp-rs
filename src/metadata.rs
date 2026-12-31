use super::*;
use std::{
    collections::BTreeSet,
    fs::File,
    io::{BufReader, Read, Seek, SeekFrom},
    path::Path,
};

/// Aseprite stores extension names in the first frame's External Files chunk.
/// Skip pixel data and limit both the directory size and the names sent to Lua.
fn plugin_keys(path: &Path) -> Result<BTreeSet<String>> {
    output::check_native(path)?;
    let mut file = BufReader::new(File::open(path)?);
    file.seek(SeekFrom::Start(128))?;
    let mut header = [0; 16];
    file.read_exact(&mut header)?;
    let end = 128 + u64::from(u32::from_le_bytes(header[..4].try_into()?));
    ensure!(
        header[4..6] == [0xfa, 0xf1] && end >= 144 && end <= file.get_ref().metadata()?.len(),
        "invalid native first frame"
    );
    let mut keys = BTreeSet::new();
    let mut pos = 144;
    let mut budget = 1 << 20;
    while pos < end {
        let mut chunk = [0; 6];
        file.read_exact(&mut chunk)?;
        let size = u64::from(u32::from_le_bytes(chunk[..4].try_into()?));
        ensure!(size >= 6 && pos + size <= end, "invalid native chunk");
        pos += size;
        if chunk[4..6] == [0x08, 0x20] {
            ensure!(size <= budget, "native extension directory too large");
            budget -= size;
            let mut data = (&mut file).take(size - 6);
            let mut record = [0; 12];
            data.read_exact(&mut record)?;
            let count = u32::from_le_bytes(record[..4].try_into()?);
            for _ in 0..count {
                data.read_exact(&mut record)?;
                let mut length = [0; 2];
                data.read_exact(&mut length)?;
                let mut bytes = vec![0; usize::from(u16::from_le_bytes(length))];
                data.read_exact(&mut bytes)?;
                if record[4] == 2 {
                    let key = String::from_utf8(bytes)?;
                    ensure!(!key.is_empty() && !key.contains('\0'), "invalid plugin key");
                    keys.insert(key);
                }
            }
        }
        file.seek(SeekFrom::Start(pos))?;
    }
    Ok(keys)
}

impl Editor {
    pub(crate) async fn prepare_asset_edit(
        &self,
        name: &str,
        mode: &str,
        a: &mut Value,
    ) -> Result<()> {
        let steps = a["operations"]
            .as_array()
            .map(Vec::as_slice)
            .unwrap_or_default();
        let mirror = name == "make_directions"
            || (name == "mirror_animation" && a["newTag"].is_string())
            || steps
                .iter()
                .any(|s| s["handler"] == "mirror_animation" && s["args"]["newTag"].is_string());
        if !mirror && name != "draw_reference" {
            return Ok(());
        }
        let reference = if name == "draw_reference" {
            Some(Path::new(a["file"].as_str().context("missing reference image")?).to_owned())
        } else {
            None
        };
        let mut keys = BTreeSet::new();
        for step in steps {
            if let Some(k) = step["args"]["pluginKey"].as_str().filter(|k| !k.is_empty()) {
                keys.insert(k.to_owned());
            }
        }
        if let Some(path) = a["sprite"]
            .as_str()
            .map(Path::new)
            .filter(|p| p.is_absolute())
        {
            if let Some(image) = &reference {
                writes::distinct(image, path)?;
            }
            if mode == "batch" && mirror && output::native(path) {
                keys.extend(plugin_keys(path)?);
            }
        }
        if mode != "batch" {
            let stage = mirror.then(tempfile::tempdir).transpose()?;
            let snapshot = stage.as_ref().map(|d| d.path().join("metadata.aseprite"));
            let query = json!({"sprite":a["sprite"],"file":snapshot,
                "expectedRevision":a["expectedRevision"],"expectedContext":a["expectedContext"]});
            let target = self.invoke("asset_target", mode, &query, true).await?["result"].take();
            if let Some(image) = &reference {
                let tab = json!({"filename":target["filename"],"original":target["source"]["file"],
                    "resolved":target["source"]["resolved"],"revision":target["source"]["revision"]});
                writes::Writes::check_new_outputs(&json!([tab]), &[image])
                    .context("Reference and target must be distinct")?;
            }
            if let Some(path) = snapshot {
                keys.extend(plugin_keys(&path)?);
            }
            // Pin the inspected Live tab, even when the caller used the active
            // tab. A temporary query tab instead binds to its disk revision.
            if mode == "live" {
                if target["temporary"] == true {
                    a["_inputRevision"] = json!(
                        target["source"]["revision"]
                            .as_str()
                            .context("missing source revision")?
                    );
                } else {
                    a["sprite"] = target["id"].clone();
                    a["expectedRevision"] = target["revision"].clone();
                }
            }
        }
        if mirror {
            ensure!(keys.len() <= 256, "too many plugin namespaces to copy");
            a["_pluginKeys"] = json!(keys);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn native_keys_respect_chunk_and_frame_limits() -> Result<()> {
        let tmp = tempfile::tempdir()?;
        let path = tmp.path().join("extensions.aseprite");
        let mut data = vec![0u8; 144];
        data[4..6].copy_from_slice(&[0xe0, 0xa5]);
        data[132..134].copy_from_slice(&[0xfa, 0xf1]);
        data.extend([0, 0, 0, 0, 8, 32, 2, 0, 0, 0]);
        data.extend([0; 8]);
        for (kind, name) in [(1, b'x'), (2, b'y')] {
            data.extend([kind, 0, 0, 0, kind, 0, 0, 0, 0, 0, 0, 0, 1, 0, name]);
        }
        let size = u32::try_from(data.len())?;
        data[..4].copy_from_slice(&size.to_le_bytes());
        data[128..132].copy_from_slice(&(size - 128).to_le_bytes());
        for extra in [0i32, -1, 1] {
            data[144..148].copy_from_slice(
                &(size - 144)
                    .checked_add_signed(extra)
                    .unwrap()
                    .to_le_bytes(),
            );
            std::fs::write(&path, &data)?;
            let keys = plugin_keys(&path);
            if extra == 0 {
                assert_eq!(keys?, BTreeSet::from(["y".to_owned()]));
            } else {
                assert!(keys.is_err());
            }
        }
        Ok(())
    }
}
