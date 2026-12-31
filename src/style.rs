use super::*;
mod measure;
use image::RgbaImage;
use measure::{Rgb, Sample, hex, rgb, rim};
pub(crate) use measure::{derive, describe};
use serde::de::{Deserializer, MapAccess, Visitor};
use sha2::{Digest, Sha256};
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

async fn publish(editor: &Editor, mode: &str, file: &Path, bytes: &[u8]) -> Result<()> {
    output::new_file(file)?;
    let mut tmp = tempfile::NamedTempFile::new_in(file.parent().context("missing directory")?)?;
    tmp.write_all(bytes)?;
    tmp.flush()?;
    editor.check_new_outputs(mode, &[file]).await?;
    tmp.persist_noclobber(file)?;
    Ok(())
}

pub async fn save(editor: &Editor, mode: &str, a: &Value) -> Result<Reply> {
    let file = profile_path(a)?;
    Rules::parse(a["profile"].clone())?;
    publish(
        editor,
        mode,
        file,
        &serde_json::to_vec_pretty(&a["profile"])?,
    )
    .await?;
    Ok(text(json!({"file":file})))
}

pub async fn save_corrected(
    editor: &Editor,
    mode: &str,
    a: &Value,
    image: &RgbaImage,
    mut meta: Value,
) -> Result<Reply> {
    ensure!(
        a["previewId"].is_string() && a["previewId"] == meta["previewId"],
        "Stale style preview. Preview the current sprite, profile and fixes again"
    );
    ensure!(
        meta["canExport"] == true,
        "Repair introduces new violations or worsens existing ones. Review the preview and change the fixes"
    );
    let file = Path::new(a["out"].as_str().context("missing PNG destination")?);
    ensure!(
        file.extension()
            .is_some_and(|s| s.eq_ignore_ascii_case("png")),
        "expected a new .png file"
    );
    publish(editor, mode, file, &frames::encode_png(image)?).await?;
    meta["file"] = json!(file);
    Ok(text(meta))
}

#[derive(serde::Serialize)]
struct Issue {
    frame: u32,
    rule: &'static str,
    actual: Value,
    // Comparable within one rule and profile. For lower bounds, smaller
    // values are worse, so reverse the direction when recording the issue.
    #[serde(skip)]
    severity: f64,
}

pub struct Rules {
    spec: Value,
    palette: BTreeSet<Rgb>,
    outline: Option<Rgb>,
    width: u32,
}

// A profile is a flat object. Validate its keys before a Value parser could
// silently replace the earlier member, including escaped spellings.
struct Profile;
impl<'de> Visitor<'de> for Profile {
    type Value = Value;
    fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("a style profile object")
    }
    fn visit_map<A: MapAccess<'de>>(self, mut input: A) -> std::result::Result<Value, A::Error> {
        let mut fields = serde_json::Map::new();
        while let Some(key) = input.next_key::<String>()? {
            if fields.contains_key(&key) {
                return Err(serde::de::Error::custom(format!(
                    "duplicate style field {key:?}"
                )));
            }
            fields.insert(key, input.next_value()?);
        }
        Ok(Value::Object(fields))
    }
}

#[derive(serde::Deserialize, serde::Serialize, Default, PartialEq, Clone, Copy)]
#[serde(rename_all = "snake_case")]
pub enum Strategy {
    #[default]
    Repair,
    Normalize,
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
        let mut reader = serde_json::Deserializer::from_slice(&bytes);
        let spec = reader.deserialize_map(Profile)?;
        reader.end()?;
        Self::parse(spec)
    }
    fn parse(spec: Value) -> Result<Self> {
        Catalog::validate(&schema(), &spec)?;
        let color = |v: &Value| -> Result<Rgb> {
            let [_, r, g, b] =
                u32::from_str_radix(&v.as_str().context("invalid RGB")?[1..], 16)?.to_be_bytes();
            Ok([r, g, b])
        };
        let mut palette = BTreeSet::new();
        if let Some(colors) = spec["palette"].as_array() {
            for c in colors {
                palette.insert(color(c)?);
            }
        }
        let outline = spec.get("outlineColor").map(color).transpose()?;
        ensure!(
            outline.is_some()
                || (spec["outlineWidth"].is_null() && spec["minOutlineCoverage"].is_null()),
            "outlineWidth and minOutlineCoverage require outlineColor"
        );
        if let Some(c) = outline {
            ensure!(
                palette.is_empty() || palette.contains(&c),
                "outlineColor must belong to palette"
            );
        }
        if let (Some(lo), Some(hi)) = (spec["minAspect"].as_f64(), spec["maxAspect"].as_f64()) {
            ensure!(lo <= hi, "minAspect exceeds maxAspect");
        }
        let width = spec["outlineWidth"].as_f64().unwrap_or(1.) as u32;
        Ok(Self {
            spec,
            palette,
            outline,
            width,
        })
    }
    pub fn check(&self, filename: &str, frames: &[u32], images: &[RgbaImage]) -> Value {
        let issues = self.issues(frames, images);
        json!({"filename":filename,"frameCount":frames.len(),"issueCount":issues.len(),"issues":issues,"profile":self.spec})
    }
    fn issues(&self, frames: &[u32], images: &[RgbaImage]) -> Vec<Issue> {
        let mut issues = Vec::new();
        for (&frame, image) in frames.iter().zip(images) {
            let mut report = |rule, actual, severity| {
                issues.push(Issue {
                    frame,
                    rule,
                    actual,
                    severity,
                })
            };
            for (key, size) in [("width", image.width()), ("height", image.height())] {
                if let Some(expected) = self.spec[key].as_f64()
                    && expected != f64::from(size)
                {
                    report(key, json!(size), (expected - f64::from(size)).abs());
                }
            }
            let sample = Sample::capture(image, Some(self));
            let colors = &sample.colors;
            let extra = &sample.extra;
            if self.spec["hardAlpha"] == true && sample.partial > 0 {
                report(
                    "hardAlpha",
                    json!({"partialPixels":sample.partial}),
                    f64::from(sample.partial),
                );
            }
            for (key, count) in [
                ("maxIsolated", sample.isolated),
                ("maxTones", sample.tones.len() as u32),
            ] {
                if self.spec[key]
                    .as_f64()
                    .is_some_and(|n| f64::from(count) > n)
                {
                    report(key, json!(count), f64::from(count));
                }
            }
            if let Some(aspect) = sample.bounds.aspect() {
                for (key, sign) in [("minAspect", -1.), ("maxAspect", 1.)] {
                    if self.spec[key]
                        .as_f64()
                        .is_some_and(|limit| sign * (aspect - limit) > 0.)
                    {
                        report(key, json!(aspect), sign * aspect);
                    }
                }
            }
            if self.outline.is_some() && sample.rim_pixels > 0 {
                let ratio = f64::from(sample.matches) / f64::from(sample.rim_pixels);
                if ratio < self.spec["minOutlineCoverage"].as_f64().unwrap_or(1.) {
                    report(
                        "outlineColor",
                        json!({"fraction":ratio,"matched":sample.matches,"total":sample.rim_pixels,"width":self.width}),
                        -ratio,
                    );
                }
            }
            if let Some(margin) = sample.bounds.margin(image)
                && self.spec["padding"]
                    .as_f64()
                    .is_some_and(|min| f64::from(margin) < min)
            {
                report("padding", json!(margin), -f64::from(margin));
            }
            if self.spec["maxColors"]
                .as_f64()
                .is_some_and(|limit| colors.len() as f64 > limit)
            {
                let count = sample.color_count(image);
                report(
                    "maxColors",
                    json!({"count":count,"lowerBound":false}),
                    count as f64,
                );
            }
            if !extra.is_empty() {
                report(
                    "palette",
                    json!({"colors":extra.iter().take(16).copied().map(hex).collect::<Vec<_>>(),"truncated":extra.len()>16,"pixels":sample.off_palette}),
                    f64::from(sample.off_palette),
                );
            }
        }
        issues
    }

    pub fn plan(
        &self,
        source: &RgbaImage,
        frame: u32,
        args: &Value,
        document: Value,
    ) -> Result<(RgbaImage, Value)> {
        let strategy = match args.get("strategy") {
            Some(value) => serde_json::from_value(value.clone())?,
            None => Strategy::default(),
        };
        let (fixed, mut meta) = self.correct(source, &args["fixes"], frame, strategy)?;
        // Bind the full-resolution input and output. The display zoom and
        // destination are deliberately independent of the reviewed pixels.
        let binding = json!([
            "style-v1",
            document,
            frame,
            source.dimensions(),
            args["file"],
            self.spec,
            args["sequence"] == true,
            strategy,
            args["fixes"]
        ]);
        let id = Sha256::new()
            .chain_update(serde_json::to_vec(&binding)?)
            .chain_update(source.as_raw())
            .chain_update(fixed.as_raw())
            .finalize();
        use std::fmt::Write as _;
        let mut key = String::with_capacity(64);
        for byte in id {
            write!(key, "{byte:02x}")?;
        }
        meta["previewId"] = json!(key);
        Ok((fixed, meta))
    }

    fn correct(
        &self,
        source: &RgbaImage,
        fixes: &Value,
        frame: u32,
        strategy: Strategy,
    ) -> Result<(RgbaImage, Value)> {
        let selected = fixes.as_array().context("choose fixes")?;
        let has = |name: &str| selected.iter().any(|item| item == name);
        let (map, clean, stroke) = (has("palette"), has("isolated"), has("outline"));
        ensure!(
            !map || !self.palette.is_empty(),
            "palette fix requires palette"
        );
        ensure!(
            !stroke || self.outline.is_some(),
            "outline fix requires outlineColor"
        );
        let report = |im: &RgbaImage| self.issues(&[frame], std::slice::from_ref(im));
        let before = report(source);
        let previous = |key: &str| before.iter().find(|i| i.rule == key);
        let normalize = strategy == Strategy::Normalize;
        // A positive allowance does not identify which sparkles to preserve.
        let ambiguous = clean
            && !normalize
            && previous("maxIsolated").is_some()
            && self.spec["maxIsolated"].as_f64() != Some(0.);
        let clean = clean && (normalize || (previous("maxIsolated").is_some() && !ambiguous));
        let mut result = source.clone();
        let mut removed = 0;
        let mut visible = 0;
        let mut nearest = HashMap::<Rgb, Rgb>::new();
        for (x, y, p) in frames::visible_pixels(source) {
            visible += 1;
            let out = result.get_pixel_mut(x, y);
            if clean && frames::neighborhood(source, x, y).1 {
                *out = image::Rgba([0; 4]);
                removed += 1;
            } else {
                let color = rgb(p);
                let target = if map && !self.palette.contains(&color) {
                    // Limit work even on high-entropy inputs. Equal distances
                    // use the lowest RGB, independent of request ordering.
                    if !nearest.contains_key(&color) {
                        ensure!(nearest.len() < 65536, "too many colors for correction");
                        let best = self
                            .palette
                            .iter()
                            .copied()
                            .min_by_key(|c| {
                                (0..3)
                                    .map(|i| i32::from(c[i]).abs_diff(i32::from(color[i])).pow(2))
                                    .sum::<u32>()
                            })
                            .context("empty palette")?;
                        nearest.insert(color, best);
                    }
                    nearest[&color]
                } else {
                    color
                };
                out.0[..3].copy_from_slice(&target);
            }
        }
        ensure!(visible > removed, "correction would leave an empty frame");
        // Removing a stray pixel or correcting an off-palette color can
        // already satisfy the coverage threshold. Reassess before painting.
        let mut remaining = report(&result);
        if stroke && (normalize || remaining.iter().any(|i| i.rule == "outlineColor")) {
            let color = self.outline.context("missing outlineColor")?;
            for y in 0..result.height() {
                for x in 0..result.width() {
                    if result.get_pixel(x, y)[3] > 0
                        && rim(
                            &result,
                            x,
                            y,
                            frames::neighborhood(&result, x, y).0,
                            self.width,
                        )
                    {
                        result.get_pixel_mut(x, y).0[..3].copy_from_slice(&color);
                    }
                }
            }
            remaining = report(&result);
        }
        let changed = source
            .pixels()
            .zip(result.pixels())
            .filter(|(a, b)| a != b)
            .count();
        let mut introduced = Vec::new();
        let mut worsened = Vec::new();
        for issue in &remaining {
            match previous(issue.rule) {
                None => introduced.push(issue.rule),
                Some(old) if issue.severity > old.severity => worsened.push(issue.rule),
                Some(_) => {}
            }
        }
        let mut meta = json!({"frame":frame,"fixes":fixes,"strategy":strategy,"changedPixels":changed,"removedPixels":removed,
            "beforeIssues":before,"remainingIssues":remaining,"newViolations":introduced,
            "worsenedViolations":worsened,"canExport":normalize || (introduced.is_empty() && worsened.is_empty())});
        if ambiguous {
            meta["warning"] = json!(
                "Positive maxIsolated allowance. Choose pixels manually or explicitly normalize all isolated pixels."
            );
        }
        Ok((result, meta))
    }
}

#[cfg(test)]
mod tests;
