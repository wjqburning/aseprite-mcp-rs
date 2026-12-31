use super::*;
use image::RgbaImage;
use std::{
    collections::BTreeSet,
    io::{Read, Write},
    path::Path,
};
pub fn schema() -> Value {
    serde_json::from_str(include_str!("../data/style.json")).expect("embedded style schema")
}

fn profile_path(a: &Value) -> Result<&Path> {
    let file = Path::new(a["file"].as_str().context("missing profile path")?);
    ensure!(
        file.extension()
            .is_some_and(|x| x.eq_ignore_ascii_case("json")),
        "expected a .json style profile"
    );
    Ok(file)
}

pub async fn save(editor: &Editor, mode: &str, a: &Value) -> Result<Reply> {
    let file = profile_path(a)?;
    editor.check_new_outputs(mode, &[file]).await?;
    let mut tmp = tempfile::NamedTempFile::new_in(file.parent().context("missing directory")?)?;
    serde_json::to_writer_pretty(&mut tmp, &a["profile"])?;
    tmp.flush()?;
    tmp.persist_noclobber(file)?;
    Ok(text(json!({"file":file})))
}

pub struct Rules {
    spec: Value,
    palette: BTreeSet<u32>,
}
impl Rules {
    pub fn read(a: &Value) -> Result<Self> {
        let file = profile_path(a)?;
        ensure!(file.is_file(), "style profile must be a regular file");
        let mut bytes = Vec::new();
        std::fs::File::open(file)?
            .take(65537)
            .read_to_end(&mut bytes)?;
        ensure!(bytes.len() <= 65536, "style profile exceeds 64 KiB");
        let spec: Value = serde_json::from_slice(&bytes)?;
        Catalog::validate(&schema(), &spec)?;
        let mut palette = BTreeSet::new();
        if let Some(colors) = spec["palette"].as_array() {
            for color in colors {
                palette.insert(u32::from_str_radix(
                    &color.as_str().context("invalid palette color")?[1..],
                    16,
                )?);
            }
        }
        Ok(Self { spec, palette })
    }
    pub fn check(&self, filename: &str, frames: &[u32], images: &[RgbaImage]) -> Value {
        let mut issues = Vec::new();
        for (&frame, image) in frames.iter().zip(images) {
            let mut report = |rule: &str, actual: Value| {
                issues.push(json!({"frame":frame,"rule":rule,"actual":actual}))
            };
            for (key, size) in [("width", image.width()), ("height", image.height())] {
                if let Some(expected) = self.spec[key].as_f64()
                    && expected != f64::from(size)
                {
                    report(key, json!(size));
                }
            }
            let mut bounds = frames::Bounds::default();
            let mut partial = 0;
            let mut colors = BTreeSet::new();
            let mut extra = BTreeSet::new();
            for (x, y, p) in frames::visible_pixels(image) {
                if p[3] != 255 {
                    partial += 1
                }
                bounds.include(x, y);
                let rgb = u32::from_be_bytes([0, p[0], p[1], p[2]]);
                // Only 256 colors can pass. Bound memory even for a photographic input.
                if colors.len() <= 256 {
                    colors.insert(rgb);
                }
                if !self.palette.is_empty() && extra.len() < 17 && !self.palette.contains(&rgb) {
                    extra.insert(rgb);
                }
            }
            if self.spec["hardAlpha"] == true && partial > 0 {
                report("hardAlpha", json!({"partialPixels":partial}));
            }
            if let Some(margin) = bounds.margin(image)
                && self.spec["padding"]
                    .as_f64()
                    .is_some_and(|min| f64::from(margin) < min)
            {
                report("padding", json!(margin));
            }
            if self.spec["maxColors"]
                .as_f64()
                .is_some_and(|limit| colors.len() as f64 > limit)
            {
                report(
                    "maxColors",
                    json!({"count":colors.len(),"lowerBound":colors.len()>256}),
                );
            }
            if !extra.is_empty() {
                report(
                    "palette",
                    json!({"colors":extra.iter().take(16).map(|c|format!("#{c:06X}")).collect::<Vec<_>>(),"truncated":extra.len()>16}),
                );
            }
        }
        json!({"filename":filename,"frameCount":frames.len(),"issueCount":issues.len(),"issues":issues,"profile":self.spec})
    }
}
