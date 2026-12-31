use super::*;
use image::{ImageFormat, Rgba, RgbaImage, imageops};
use serde::{Deserialize, Serialize};
use std::{io::Cursor, path::Path};

const PREVIEW_PIXELS: u64 = 16 << 20;

#[derive(Debug, Clone, Copy, Deserialize, Serialize)]
pub struct Point {
    pub x: f64,
    pub y: f64,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Sequence {
    filename: String,
    style_revision: Option<String>,
    pub width: u32,
    pub height: u32,
    pub columns: u32,
    pub frames: Vec<u32>,
    pub durations_ms: Vec<u32>,
    markers: Vec<Option<Point>>,
    outside: Vec<bool>,
}
fn png(image: &RgbaImage, meta: Value) -> Result<Reply> {
    Ok(media(meta, "image/png", &encode_png(image)?))
}
pub(crate) fn encode_png(image: &RgbaImage) -> Result<Vec<u8>> {
    let mut buf = Cursor::new(Vec::new());
    image.write_to(&mut buf, ImageFormat::Png)?;
    Ok(buf.into_inner())
}
fn number(a: &Value, key: &str, def: u32) -> u32 {
    a[key].as_f64().map(|f| f as u32).unwrap_or(def)
}
impl Sequence {
    pub fn check(&self, path: &Path) -> Result<(u32, u32)> {
        let n = self.frames.len();
        ensure!(
            (1..=512).contains(&n)
                && (1..=512).contains(&self.columns)
                && (1..=65535).contains(&self.width)
                && (1..=65535).contains(&self.height)
                && self.durations_ms.len() == n
                && self.markers.len() == n
                && self.outside.len() == n,
            "invalid frame metadata"
        );
        let w = self.width * self.columns;
        let h = self.height * (n as u32).div_ceil(self.columns);
        ensure!(
            u64::from(w) * u64::from(h) <= 8 << 20 && image::image_dimensions(path)? == (w, h),
            "invalid frame atlas dimensions"
        );
        Ok((w, h))
    }
    fn load(&self, path: &Path) -> Result<Vec<RgbaImage>> {
        self.check(path)?;
        let src = image::open(path)?.into_rgba8();
        if self.frames.len() == 1 && self.columns == 1 {
            return Ok(vec![src]);
        }
        Ok((0..self.frames.len() as u32)
            .map(|i| {
                imageops::crop_imm(
                    &src,
                    i % self.columns * self.width,
                    i / self.columns * self.height,
                    self.width,
                    self.height,
                )
                .to_image()
            })
            .collect())
    }
}

struct Baseline {
    key: Value,
    id: String,
    image: RgbaImage,
    created: std::time::Instant,
}
#[derive(Default)]
pub(crate) struct PreviewCache(std::sync::Mutex<Option<Baseline>>);

pub(crate) struct Increment<'a> {
    cache: &'a PreviewCache,
    key: Value,
    base: String,
}
// A Live path or title may now select a different tab. Use the document
// actually rendered, including on the first preview returned with an edit.
fn bind_document(reply: &mut Value, increment: &mut Option<Increment<'_>>) {
    if let Some(target) = reply
        .as_object_mut()
        .and_then(|r| r.remove("previewDocument"))
        && let Some(request) = increment
    {
        request.key = json!([request.key, target]);
    }
}
impl PreviewCache {
    // One opt-in image per stdio connection, at most 2048² RGBA pixels.
    pub fn expire(&self) {
        if let Ok(mut slot) = self.0.lock()
            && slot
                .as_ref()
                .is_some_and(|s| s.created.elapsed() >= Duration::from_secs(60))
        {
            *slot = None;
        }
    }
    pub fn request(&self, mode: &str, a: &Value) -> Result<Option<Increment<'_>>> {
        let opts = a.get("feedback").unwrap_or(a);
        let Some(base) = opts["delta"].as_str() else {
            return Ok(None);
        };
        ensure!(
            (a["sprite"].is_number() || a["sprite"].as_str().is_some_and(|s| !s.trim().is_empty()))
                && opts["frame"].is_number()
                && ["frames", "from", "to", "tag"]
                    .iter()
                    .all(|k| opts[*k].is_null()),
            "delta requires an explicit sprite and single frame"
        );
        ensure!(
            opts["layer"].as_str().is_none_or(|s| !s.trim().is_empty()),
            "delta requires a nonblank layer or no layer for a composite"
        );
        ensure!(
            opts["include"]
                .as_array()
                .is_none_or(|list| list.iter().any(|v| v == "preview")),
            "delta requires preview feedback"
        );
        let key = json!([
            mode,
            a["sprite"],
            opts["frame"],
            opts["layer"],
            opts["crop"],
            number(opts, "maxSize", 512),
            opts["checkerboard"] != false,
            opts["pixelGrid"] != false
        ]);
        Ok(Some(Increment {
            cache: self,
            key,
            base: base.to_owned(),
        }))
    }
}

fn preview_png(
    image: RgbaImage,
    meta: &mut Value,
    request: Option<&Increment<'_>>,
) -> Result<Option<Vec<u8>>> {
    let Some(req) = request else {
        return Ok(Some(encode_png(&image)?));
    };
    let mut slot = req
        .cache
        .0
        .lock()
        .map_err(|_| anyhow::anyhow!("preview cache unavailable"))?;
    let id = session::random_id()?;
    let (w, h) = image.dimensions();
    let mut info = json!({"id":id,"kind":"full","width":w,"height":h});
    let mut region = None;
    if let Some(old) = slot.as_ref().filter(|s| {
        s.id == req.base
            && s.key == req.key
            && s.image.dimensions() == (w, h)
            && s.created.elapsed() < Duration::from_secs(60)
    }) {
        // Unlike visible-pixel statistics, a transport patch must preserve
        // even RGB bytes under zero alpha.
        let mut bounds = Bounds::default();
        let mut count = 0u32;
        for (i, (a, b)) in old.image.pixels().zip(image.pixels()).enumerate() {
            if a != b {
                bounds.include(i as u32 % w, i as u32 / w);
                count += 1;
            }
        }
        info["base"] = json!(old.id);
        info["bounds"] = bounds.rect();
        info["changedPixels"] = json!(count);
        match bounds.0 {
            None => info["kind"] = json!("unchanged"),
            Some((x, y, r, b)) if (r - x + 1, b - y + 1) != (w, h) => {
                info["kind"] = json!("patch");
                region = Some(imageops::crop_imm(&image, x, y, r - x + 1, b - y + 1).to_image());
            }
            _ => {}
        }
    }
    let bytes = if info["kind"] == "unchanged" {
        None
    } else {
        Some(encode_png(region.as_ref().unwrap_or(&image))?)
    };
    meta["delta"] = info;
    *slot = Some(Baseline {
        key: req.key.clone(),
        id,
        image,
        created: std::time::Instant::now(),
    });
    Ok(bytes)
}

// The temporary image belongs to one dispatch, independent of any save path.
pub(crate) struct Feedback<'a> {
    dir: tempfile::TempDir,
    options: Value,
    increment: Option<Increment<'a>>,
}
impl<'a> Feedback<'a> {
    pub fn prepare(args: &mut Value, increment: Option<Increment<'a>>) -> Result<Option<Self>> {
        let Some(request) = args.get_mut("feedback") else {
            return Ok(None);
        };
        let task = Self {
            dir: tempfile::tempdir()?,
            options: request.take(),
            increment,
        };
        *request = json!({"out":task.path(),"frame":task.options["frame"],"checkBounds":task.wants("validate")});
        Ok(Some(task))
    }

    fn path(&self) -> std::path::PathBuf {
        self.dir.path().join("frame.png")
    }

    fn wants(&self, part: &str) -> bool {
        self.options["include"]
            .as_array()
            .is_none_or(|items| items.iter().any(|v| v == part))
    }

    // Only called after the normal save and recovery checks. Any failure here
    // describes feedback, never a reason to retry a non-idempotent edit.
    pub fn finish(mut self, mut reply: Value) -> Reply {
        bind_document(&mut reply, &mut self.increment);
        let fields = reply.as_object_mut().expect("checked editor response");
        fields.remove("ok");
        let capture = fields.remove("capture");
        let error = fields.remove("captureError");
        let mut result = json!({"frame":self.options["frame"], "ok":true});
        let bytes = match self.render(capture, error, &mut result) {
            Ok(bytes) => bytes,
            Err(e) => {
                result["errors"]["capture"] = json!(format!("{e:#}"));
                None
            }
        };
        if let Some(errors) = result["errors"].as_object() {
            let detail = errors
                .iter()
                .map(|(part, e)| format!("{part}: {}", e.as_str().unwrap_or_default()))
                .collect::<Vec<_>>()
                .join(", ");
            result["ok"] = json!(false);
            result["error"] = json!(format!(
                "Edit applied. Do not repeat it. Feedback failed: {detail}"
            ));
        }
        reply["editApplied"] = json!(true);
        reply["feedback"] = result;
        match bytes {
            Some(bytes) => media(reply, "image/png", &bytes),
            None => text(reply),
        }
    }

    fn render(
        &self,
        capture: Option<Value>,
        error: Option<Value>,
        result: &mut Value,
    ) -> Result<Option<Vec<u8>>> {
        if let Some(error) = error {
            anyhow::bail!("{}", error.as_str().unwrap_or("capture failed"));
        }
        let s: Sequence = serde_json::from_value(capture.context("missing frame capture")?)?;
        ensure!(
            s.frames == [number(&self.options, "frame", 0)] && s.columns == 1,
            "unexpected captured frame"
        );
        let images = s.load(&self.path())?;
        let mut record = |part: &str, value: Result<Value>| match value {
            Ok(v) => result[part] = v,
            Err(e) => result["errors"][part] = json!(format!("{e:#}")),
        };
        let stats = self.wants("stats");
        let checks = self.wants("validate");
        if stats || checks {
            let m = measure(&images[0]);
            if stats {
                record(
                    "stats",
                    analyze(&images[0], s.frames[0], Some(&m), &self.options),
                );
            }
            if checks {
                record("validate", validate(&s, &images, &[m], &self.options));
            }
        }
        if !self.wants("preview") {
            return Ok(None);
        }
        let mut meta = json!({"frames":s.frames,"columns":1,"rows":1,"gap":0,
            "frameWidth":s.width,"frameHeight":s.height,"width":s.width,"height":s.height});
        let image = preview_image(&images[0], &self.options, &mut meta);
        match preview_png(image, &mut meta, self.increment.as_ref()) {
            Ok(bytes) => {
                record("preview", Ok(meta));
                Ok(bytes)
            }
            Err(e) => {
                record("preview", Err(e));
                Ok(None)
            }
        }
    }
}

impl Editor {
    pub async fn preview(
        &self,
        name: &str,
        mode: &str,
        mut a: Value,
        mut increment: Option<Increment<'_>>,
    ) -> Result<Reply> {
        let d = tempfile::tempdir()?;
        let out = d.path().join("preview.png");
        a["out"] = json!(out);
        let mut reply = self.invoke(name, mode, &a, true).await?;
        bind_document(&mut reply, &mut increment);
        let mut meta = reply["result"].take();
        meta.as_object_mut()
            .context("missing preview metadata")?
            .remove("file");
        let (w, h) = image::image_dimensions(&out)?;
        ensure!(
            u64::from(w) * u64::from(h) <= PREVIEW_PIXELS && w.min(h) > 0,
            "preview exceeds 16 megapixels; request a crop"
        );
        let src = image::open(out)?.into_rgba8();
        let image = preview_image(&src, &a, &mut meta);
        Ok(match preview_png(image, &mut meta, increment.as_ref())? {
            Some(bytes) => media(meta, "image/png", &bytes),
            None => text(meta),
        })
    }
}

fn preview_image(src: &RgbaImage, a: &Value, meta: &mut Value) -> RgbaImage {
    let (w, h) = src.dimensions();
    let limit = number(a, "maxSize", 512);
    let scale = (limit / w.max(h)).max(1);
    let cell = 8_u32.div_ceil(scale) * scale;
    let gap = number(meta, "gap", 0);
    let fw = number(meta, "frameWidth", 0);
    let fh = number(meta, "frameHeight", 0);
    // Sample directly into the final buffer. Downscaling a large strip
    // must not allocate another full-size RGBA image for compositing.
    let dimensions = |n: u32| {
        if w.max(h) > limit {
            let longest = u64::from(w.max(h));
            ((u64::from(n) * u64::from(limit) + longest / 2) / longest).max(1) as u32
        } else {
            n * scale
        }
    };
    let (dw, dh) = (dimensions(w), dimensions(h));
    let sample = |p: u32, source: u32, dest: u32| {
        ((2 * u64::from(p) + 1) * u64::from(source) / (2 * u64::from(dest))) as u32
    };
    let dst = RgbaImage::from_fn(dw, dh, |x, y| {
        let (sx, sy) = (sample(x, w, dw), sample(y, h, dh));
        if gap > 0 && a["crop"].is_null() && (sx % (fw + gap) >= fw || sy % (fh + gap) >= fh) {
            return Rgba([64, 64, 64, 255]);
        }
        let mut c = *src.get_pixel(sx, sy);
        if a["checkerboard"] != false {
            let bg = 204 - 51 * ((x / cell + y / cell) % 2);
            let alpha = u32::from(c[3]);
            for v in &mut c.0[..3] {
                *v = ((u32::from(*v) * alpha + bg * (255 - alpha) + 127) / 255) as u8
            }
            c[3] = 255;
        }
        if a["pixelGrid"] != false && scale >= 8 && (x % scale == 0 || y % scale == 0) {
            for v in &mut c.0[..3] {
                *v = ((u32::from(*v) * 85 + 50) / 100) as u8
            }
        }
        c
    });
    meta["previewScale"] = if w.max(h) > limit {
        json!(f64::from(limit) / f64::from(w.max(h)))
    } else {
        json!(scale)
    };
    dst
}

impl Editor {
    async fn render_sequence(
        &self,
        name: &str,
        mode: &str,
        a: &Value,
    ) -> Result<(Sequence, Vec<RgbaImage>)> {
        let d = tempfile::tempdir()?;
        let out = d.path().join("frames.png");
        let style = matches!(
            name,
            "check_style" | "derive_style" | "preview_style" | "correct_style" | "compare_style"
        );
        let mut req = json!({"out":out,"checkBounds":name=="validate_animation","uniqueFrames":matches!(name,"check_style"|"derive_style"),
            "style":style,"singleImage":style && a["sequence"]!=true});
        for k in ["sprite", "frame", "frames", "tag", "anchor"] {
            if let Some(v) = a.get(k) {
                req[k] = v.clone()
            }
        }
        // Pin path aliases to the live canvas. A disk reference intentionally
        // uses Batch, even when the corresponding tab has unsaved changes.
        if style
            && mode == "live"
            && let Some(path) = a["sprite"]
                .as_str()
                .map(Path::new)
                .filter(|p| p.is_absolute())
            && let Some(id) = writes::live_sprite_id(&self.open_documents().await?, path)?
        {
            req["sprite"] = json!(id);
        }
        if name == "compare_frames" {
            req["frames"] = json!([a["from"], a["to"]]);
        }
        if matches!(name, "extract_palette" | "analyze_sprite") && a["frame"].is_null() {
            req["active"] = json!(true)
        }
        let s: Sequence = serde_json::from_value(
            self.invoke("inspect_frames", mode, &req, true).await?["result"].take(),
        )?;
        let images = s.load(&out)?;
        Ok((s, images))
    }

    pub async fn inspect(&self, name: &str, mode: &str, a: &Value) -> Result<Reply> {
        let (s, images) = self.render_sequence(name, mode, a).await?;
        let scale = number(a, "scale", 1);
        ensure!(
            matches!(name, "compare_style" | "preview_style")
                || u64::from(s.width)
                    * u64::from(s.height)
                    * images.len() as u64
                    * u64::from(scale * scale)
                    <= PREVIEW_PIXELS,
            "scaled output exceeds 16 megapixels; lower scale or select fewer frames"
        );
        match name {
            "analyze_sprite" | "extract_palette" => {
                let metrics = (name == "analyze_sprite").then(|| measure(&images[0]));
                analyze(&images[0], s.frames[0], metrics.as_ref(), a).map(text)
            }
            "check_style" => Ok(text(style::Rules::read(a)?.check(
                &s.filename,
                &s.frames,
                &images,
            ))),
            "derive_style" => style::derive(&s.frames, &images).map(text),
            "compare_style" => {
                let file = a["reference"].as_str().context("missing reference")?;
                ensure!(Path::new(file).is_file(), "missing reference file");
                let req = json!({"sprite":file,"frame":number(a,"referenceFrame",1),"sequence":a["referenceSequence"]==true});
                let (reference, original) = self.render_sequence(name, "batch", &req).await?;
                let meta = json!({"reference":file,"referenceFrame":reference.frames[0],"filename":s.filename,"frame":s.frames[0]});
                style_comparison(&original[0], &images[0], scale, meta)
            }
            "preview_style" | "correct_style" => {
                let rules = style::Rules::read(a)?;
                let document = json!([
                    mode,
                    a["sprite"],
                    a["styleSession"],
                    s.filename,
                    s.style_revision
                ]);
                let (fixed, meta) = rules.plan(&images[0], s.frames[0], a, document)?;
                if name == "preview_style" {
                    style_comparison(&images[0], &fixed, scale, meta)
                } else {
                    style::save_corrected(self, mode, a, &fixed, meta).await
                }
            }
            "compare_frames" => compare(&s, &images, scale),
            "validate_animation" => {
                let metrics: Vec<_> = images.iter().map(measure).collect();
                validate(&s, &images, &metrics, a).map(text)
            }
            "preview_animation" => {
                let path = a["file"].as_str();
                if let Some(file) = path {
                    self.check_new_outputs(mode, &[Path::new(file)]).await?;
                }
                crate::animation::encode(&s, &images, scale, path)
            }
            _ => anyhow::bail!("unknown frame operation"),
        }
    }
}

#[derive(Default)]
pub(crate) struct Bounds(Option<(u32, u32, u32, u32)>);
impl Bounds {
    pub(crate) fn aspect(&self) -> Option<f64> {
        self.0
            .map(|(l, t, r, b)| f64::from(r - l + 1) / f64::from(b - t + 1))
    }
    pub fn margin(&self, image: &RgbaImage) -> Option<u32> {
        self.0.map(|(l, t, r, b)| {
            l.min(t)
                .min(image.width() - r - 1)
                .min(image.height() - b - 1)
        })
    }
    pub fn include(&mut self, x: u32, y: u32) {
        let (l, t, r, b) = self.0.unwrap_or((x, y, x, y));
        self.0 = Some((l.min(x), t.min(y), r.max(x), b.max(y)));
    }
    pub(crate) fn rect(&self) -> Value {
        self.0.map_or(
            Value::Null,
            |(x, y, r, b)| json!({"x":x,"y":y,"width":r-x+1,"height":b-y+1}),
        )
    }
}
#[derive(Default)]
struct Metrics {
    visible: u32,
    isolated: u32,
    perimeter: u32,
    center: Option<Point>,
    bounds: Bounds,
}
pub(crate) fn visible_pixels(im: &RgbaImage) -> impl Iterator<Item = (u32, u32, &Rgba<u8>)> {
    im.enumerate_pixels().filter(|(_, _, p)| p[3] != 0)
}

pub(crate) fn neighborhood(im: &RgbaImage, x: u32, y: u32) -> (u32, bool) {
    let mut exposed = 0;
    let mut isolated = true;
    for (dx, dy) in [
        (1, 0),
        (-1, 0),
        (0, 1),
        (0, -1),
        (1, 1),
        (1, -1),
        (-1, 1),
        (-1, -1),
    ] {
        if im
            .get_pixel_checked(x.wrapping_add_signed(dx), y.wrapping_add_signed(dy))
            .is_some_and(|p| p[3] != 0)
        {
            isolated = false;
        } else if dx == 0 || dy == 0 {
            exposed += 1;
        }
    }
    (exposed, isolated)
}

fn measure(im: &RgbaImage) -> Metrics {
    let mut m = Metrics::default();
    let (mut wx, mut wy, mut total) = (0u64, 0u64, 0u64);
    for (x, y, p) in visible_pixels(im) {
        let alpha = u64::from(p[3]);
        m.visible += 1;
        wx += u64::from(x) * alpha;
        wy += u64::from(y) * alpha;
        total += alpha;
        m.bounds.include(x, y);
        let (edges, isolated) = neighborhood(im, x, y);
        m.perimeter += edges;
        if isolated {
            m.isolated += 1
        }
    }
    if total != 0 {
        m.center = Some(Point {
            x: wx as f64 / total as f64,
            y: wy as f64 / total as f64,
        })
    }
    m
}

fn analyze(im: &RgbaImage, frame: u32, metrics: Option<&Metrics>, a: &Value) -> Result<Value> {
    let mut bins = HashMap::<[u8; 4], u32>::new();
    for (_, _, p) in visible_pixels(im) {
        *bins.entry(p.0).or_default() += 1;
        ensure!(
            bins.len() <= 262144,
            "more than 262144 distinct colors; analyze a smaller image"
        );
    }
    let mut top: Vec<_> = bins.into_iter().collect();
    top.sort_unstable_by_key(|&(rgba, n)| (std::cmp::Reverse(n), rgba));
    let count = top.len();
    let limit = if metrics.is_none() {
        number(a, "limit", 16)
    } else {
        number(a, "topColors", 12)
    };
    let colors: Vec<_> = top
        .into_iter()
        .take(limit as usize)
        .map(|(c, n)| json!({"rgba":format!("#{:08x}",u32::from_be_bytes(c)),"count":n}))
        .collect();
    let Some(m) = metrics else {
        return Ok(
            json!({"frame":frame,"colors":colors.iter().map(|v|&v["rgba"]).collect::<Vec<_>>(),"swatches":colors,"colorCount":count}),
        );
    };
    Ok(
        json!({"frame":frame,"width":im.width(),"height":im.height(),"visiblePixels":m.visible,"bounds":m.bounds.rect(),
 "centroid":m.center,"coverage":m.visible as f64/(im.width()*im.height()) as f64,"perimeter":m.perimeter,
 "isolatedPixels":m.isolated,"colorCount":count,"topColors":colors}),
    )
}

#[derive(Default)]
struct Delta {
    added: u32,
    removed: u32,
    recolored: u32,
    union: u32,
    bounds: Bounds,
}
impl Delta {
    fn count(&self) -> u32 {
        self.added + self.removed + self.recolored
    }
    fn ratio(&self) -> f64 {
        self.count() as f64 / self.union.max(1) as f64
    }
}
fn difference(a: &RgbaImage, b: &RgbaImage, mut mark: impl FnMut(u32, u32, Rgba<u8>)) -> Delta {
    let mut d = Delta::default();
    // Visit the union of the two rectangles, never the potentially huge
    // padded canvas formed by a very wide and a very tall sprite.
    let clear = Rgba([0; 4]);
    for y in 0..a.height().max(b.height()) {
        let row_width = |im: &RgbaImage| if y < im.height() { im.width() } else { 0 };
        for x in 0..row_width(a).max(row_width(b)) {
            let l = a.get_pixel_checked(x, y).unwrap_or(&clear);
            let r = b.get_pixel_checked(x, y).unwrap_or(&clear);
            if l[3] == 0 && r[3] == 0 {
                continue;
            }
            d.union += 1;
            if l == r {
                continue;
            }
            d.bounds.include(x, y);
            let color = if l[3] == 0 {
                d.added += 1;
                [32, 206, 114, 255]
            } else if r[3] == 0 {
                d.removed += 1;
                [244, 66, 90, 255]
            } else {
                d.recolored += 1;
                [255, 194, 38, 255]
            };
            mark(x, y, Rgba(color));
        }
    }
    d
}
fn style_comparison(
    left: &RgbaImage,
    right: &RgbaImage,
    scale: u32,
    mut meta: Value,
) -> Result<Reply> {
    let w = left.width().max(right.width());
    let h = left.height().max(right.height());
    let requested = scale;
    let mut scale = scale;
    let mut step = 1u32;
    let fits = |zoom: u32, div: u32| {
        3 * u64::from(w.div_ceil(div)) * u64::from(h.div_ceil(div)) * u64::from(zoom * zoom)
            <= PREVIEW_PIXELS
    };
    while scale > 1 && !fits(scale, step) {
        scale -= 1;
    }
    while !fits(scale, step) {
        step *= 2;
    }
    let (pw, ph) = (w.div_ceil(step), h.div_ceil(step));
    let mut sheet = RgbaImage::new(pw * 3, ph);
    for (offset, panel) in [(0, left), (pw, right)] {
        if step == 1 {
            imageops::replace(&mut sheet, panel, i64::from(offset), 0);
        } else {
            // Keep a visible sample per cell so sparse artwork doesn't vanish.
            for (x, y, pixel) in visible_pixels(panel) {
                sheet.put_pixel(offset + x / step, y / step, *pixel);
            }
        }
    }
    let d = difference(left, right, |x, y, color| {
        sheet.put_pixel(2 * pw + x / step, y / step, color)
    });
    meta["panels"] = json!(["reference", "candidate", "diff"]);
    meta["requestedScale"] = json!(requested);
    meta["scale"] = json!(f64::from(scale) / f64::from(step));
    meta["sampleStep"] = json!(step);
    if step > 1 {
        meta["previewNote"] = json!(
            "Reduced display only. A cell may combine differences. Metrics and export use full resolution."
        );
    }
    meta["referenceMetrics"] = style::describe(left);
    meta["candidateMetrics"] = style::describe(right);
    meta["difference"] = json!({"added":d.added,"removed":d.removed,"recolored":d.recolored,
        "changedPixels":d.count(),"bounds":d.bounds.rect(),"visibleUnion":d.union,
        "silhouetteIoU":(d.union>0).then(||f64::from(d.union-d.added-d.removed)/f64::from(d.union))});
    meta["review"] = json!(
        "Top-left aligned. Green added, red removed, gold color/alpha. Visually assess proportions, outline rhythm, light direction and shading. Separate pose changes from style. Overlap is not a style score."
    );
    if scale > 1 {
        sheet = imageops::resize(
            &sheet,
            3 * pw * scale,
            ph * scale,
            imageops::FilterType::Nearest,
        );
    }
    png(&sheet, meta)
}

fn compare(s: &Sequence, images: &[RgbaImage], scale: u32) -> Result<Reply> {
    let [a, b] = images else {
        anyhow::bail!("expected two frames")
    };
    let mut mask = RgbaImage::new(s.width, s.height);
    let d = difference(a, b, |x, y, p| mask.put_pixel(x, y, p));
    let mut meta = json!({"from":s.frames[0],"to":s.frames[1],"added":d.added,"removed":d.removed,"recolored":d.recolored,
    "changedPixels":d.count(),"changeRatio":d.ratio(),"bounds":d.bounds.rect(),"scale":scale});
    if let (Some(l), Some(r)) = (measure(a).center, measure(b).center) {
        meta["centroidShift"] = json!(Point {
            x: r.x - l.x,
            y: r.y - l.y
        })
    }
    if scale > 1 {
        mask = imageops::resize(
            &mask,
            s.width * scale,
            s.height * scale,
            imageops::FilterType::Nearest,
        )
    }
    png(&mask, meta)
}

fn validate(s: &Sequence, images: &[RgbaImage], metrics: &[Metrics], a: &Value) -> Result<Value> {
    let lo = number(a, "minDurationMs", 20);
    let hi = number(a, "maxDurationMs", 1000);
    ensure!(hi >= lo, "maxDurationMs must be at least minDurationMs");
    let plan = a["planRepairs"] == true;
    ensure!(!plan || hi <= 65535, "repair duration must fit 1..65535 ms");
    let mut fixes = std::collections::BTreeMap::new();
    let mut issues = Vec::new();
    let mut reference = None::<Point>;
    let n = images.len();
    for (i, im) in images.iter().enumerate() {
        let mut report = |kind: &str, mut obj: Value| {
            obj["kind"] = json!(kind);
            obj["frame"] = json!(s.frames[i]);
            issues.push(obj)
        };
        let ms = s.durations_ms[i];
        if !(lo..=hi).contains(&ms) {
            if plan {
                fixes.insert(
                    s.frames[i],
                    json!({"frame":s.frames[i],"expectedMs":ms,"durationMs":ms.clamp(lo,hi)}),
                );
            }
            report("duration", json!({"durationMs":ms}))
        }
        let m = &metrics[i];
        if m.visible == 0 {
            report("empty", json!({}))
        }
        if m.isolated > 0 {
            report("isolated_pixels", json!({"count":m.isolated}))
        }
        if s.outside[i] {
            report("cel_outside_canvas", json!({}))
        }
        if let Some(name) = a["anchor"].as_str() {
            if let Some(p) = s.markers[i] {
                let first = *reference.get_or_insert(p);
                let dist = (p.x - first.x).hypot(p.y - first.y);
                if dist > a["maxAnchorDrift"].as_f64().unwrap_or(0.0) {
                    report(
                        "anchor_drift",
                        json!({"name":name,"distance":dist,"reference":first,"actual":p}),
                    )
                }
            } else {
                report("missing_anchor", json!({"name":name}))
            }
        }
        if n < 2 || (i == 0 && a["loop"] == false) {
            continue;
        }
        let prev = (i + n - 1) % n;
        let d = difference(&images[prev], im, |_, _, _| {});
        let pair = json!({"previous":s.frames[prev],"loop":i==0,"changeRatio":d.ratio()});
        if d.count() == 0 {
            report("duplicate", pair)
        } else if d.ratio() > a["maxChangeRatio"].as_f64().unwrap_or(0.75) {
            report("large_change", pair)
        }
    }
    let mut result = json!({"frameCount":n,"totalDurationMs":s.durations_ms.iter().sum::<u32>(),"issueCount":issues.len(),"issues":issues});
    if plan {
        result["repairPlan"] = json!(fixes.into_values().collect::<Vec<_>>());
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sequence(width: u32, frames: Vec<u32>) -> Sequence {
        Sequence {
            filename: String::new(),
            style_revision: None,
            width,
            height: 1,
            columns: 1,
            durations_ms: vec![83; frames.len()],
            markers: vec![None; frames.len()],
            outside: vec![false; frames.len()],
            frames,
        }
    }
    fn bytes(reply: Reply) -> Result<Vec<u8>> {
        Ok(STANDARD.decode(
            serde_json::to_value(reply)?["content"][0]["data"]
                .as_str()
                .unwrap(),
        )?)
    }
    #[test]
    #[ignore = "local timing experiment, run in release mode with --nocapture"]
    fn preview_costs() -> Result<()> {
        use std::{hint::black_box, time::Instant};
        let cache = PreviewCache::default();
        let mut opts = json!({"sprite":"a","frame":1,"delta":"start","maxSize":512});
        let mut meta = json!({});
        let mut source = RgbaImage::from_fn(64, 64, |x, y| {
            let [_, r, g, b] = (x * 13791 + y * 2718281).to_be_bytes();
            Rgba([r, g, b, 255])
        });
        let mut samples = [Duration::ZERO; 4];
        for i in 0..=50 {
            source.put_pixel(7, 4, Rgba([i, 0, 0, 255]));
            let t = Instant::now();
            let image = preview_image(&source, &opts, &mut meta);
            let rendered = Instant::now();
            black_box(encode_png(&image)?);
            let encoded = Instant::now();
            black_box(preview_png(
                image,
                &mut meta,
                cache.request("batch", &opts)?.as_ref(),
            )?);
            let patched = Instant::now();
            black_box(analyze(&source, 1, Some(&measure(&source)), &opts)?);
            let measured = Instant::now();
            if i != 0 {
                samples[0] += rendered - t;
                samples[1] += encoded - rendered;
                samples[2] += patched - encoded;
                samples[3] += measured - patched;
                assert_eq!(meta["delta"]["kind"], "patch");
            }
            opts["delta"] = meta["delta"]["id"].clone();
        }
        eprintln!(
            "mean Rust display, full PNG, delta+PNG, stats: {:?}",
            samples.map(|v| v / 50)
        );
        Ok(())
    }
    #[test]
    fn incremental_png_preserves_hidden_channels_and_resets() -> Result<()> {
        let cache = PreviewCache::default();
        let mut opts = json!({"sprite":"a","frame":1,"delta":"start"});
        let mut meta = json!({});
        let mut im = RgbaImage::new(64, 64);
        let send = |args: &Value, image: &RgbaImage, meta: &mut Value| {
            preview_png(image.clone(), meta, cache.request("batch", args)?.as_ref())
        };
        assert!(send(&opts, &im, &mut meta)?.is_some());
        opts["delta"] = meta["delta"]["id"].clone();
        im.put_pixel(63, 0, Rgba([12, 34, 56, 0]));
        let patch = image::load_from_memory(&send(&opts, &im, &mut meta)?.unwrap())?.into_rgba8();
        assert_eq!(patch.dimensions(), (1, 1));
        assert_eq!(patch.get_pixel(0, 0), im.get_pixel(63, 0));
        assert_eq!(meta["delta"]["bounds"]["x"], 63);
        // Replaying a consumed baseline, even with identical pixels, resynchronizes.
        assert!(send(&opts, &im, &mut meta)?.is_some());
        assert_eq!(meta["delta"]["kind"], "full");
        opts["delta"] = meta["delta"]["id"].clone();
        opts["sprite"] = json!("b");
        assert!(send(&opts, &im, &mut meta)?.is_some());
        opts["delta"] = meta["delta"]["id"].clone();
        assert!(send(&opts, &im, &mut meta)?.is_none());
        opts["delta"] = meta["delta"]["id"].clone();
        cache.0.lock().unwrap().as_mut().unwrap().created -= Duration::from_secs(61);
        cache.expire();
        assert!(cache.0.lock().unwrap().is_none());
        assert!(send(&opts, &im, &mut meta)?.is_some());
        Ok(())
    }
    #[test]
    fn feedback_uses_original_pixels_for_stats_and_checks() -> Result<()> {
        let mut args = json!({"feedback":{"frame":2,"maxSize":64}});
        let task = Feedback::prepare(&mut args, None)?.unwrap();
        assert_eq!(args["feedback"]["checkBounds"], true);
        let mut image = RgbaImage::new(2, 1);
        image.put_pixel(1, 0, Rgba([1, 2, 3, 128]));
        image.save(task.path())?;
        let reply = task.finish(json!({"ok":true,"result":{"drawn":1},
            "capture":{"filename":"test.aseprite","frames":[2],"columns":1,"width":2,"height":1,
                "durationsMs":[100],"markers":[null],"outside":[true]}}));
        let content = serde_json::to_value(reply)?["content"].take();
        let png = STANDARD.decode(content[0]["data"].as_str().unwrap())?;
        assert_eq!(
            image::load_from_memory(&png)?.into_rgba8().dimensions(),
            (64, 32)
        );
        let body: Value = serde_json::from_str(content[1]["text"].as_str().unwrap())?;
        let feedback = &body["feedback"];
        assert_eq!(feedback["ok"], true);
        assert_eq!(feedback["preview"]["frames"], json!([2]));
        assert_eq!(feedback["stats"]["visiblePixels"], 1);
        assert_eq!(feedback["stats"]["topColors"][0]["rgba"], "#01020380");
        assert_eq!(
            feedback["validate"]["issues"],
            json!([
                {"frame":2,"kind":"isolated_pixels","count":1},
                {"frame":2,"kind":"cel_outside_canvas"}
            ])
        );
        Ok(())
    }

    #[test]
    fn feedback_failure_preserves_committed_result() -> Result<()> {
        let mut args = json!({"feedback":{"frame":1}});
        let task = Feedback::prepare(&mut args, None)?.unwrap();
        let path = task.path();
        std::fs::write(&path, b"bad png")?;
        let reply = task.finish(json!({"ok":true,"result":{"steps":[1,2]},
            "saved":["edit.aseprite"],"recoveryWarning":"draft failed",
            "capture":{"filename":"test.aseprite","frames":[1],"columns":1,"width":2,"height":2,
                "durationsMs":[100],"markers":[null],"outside":[false]}}));
        assert_ne!(reply.is_error, Some(true));
        let content = serde_json::to_value(reply)?["content"].take();
        assert_eq!(content.as_array().unwrap().len(), 1);
        let body: Value = serde_json::from_str(content[0]["text"].as_str().unwrap())?;
        assert_eq!(body["result"]["steps"], json!([1, 2]));
        assert_eq!(body["saved"], json!(["edit.aseprite"]));
        assert_eq!(body["recoveryWarning"], "draft failed");
        assert_eq!(body["editApplied"], true);
        assert_eq!(body["feedback"]["ok"], false);
        assert!(body.get("capture").is_none() && !path.exists());
        Ok(())
    }

    #[test]
    fn animation_roundtrip() -> Result<()> {
        let red = [255, 0, 0, 255];
        let mut a = RgbaImage::new(2, 1);
        a.put_pixel(0, 0, Rgba(red));
        a.put_pixel(1, 0, Rgba([20, 30, 40, 127]));
        let images = [a.clone(), RgbaImage::new(2, 1), a];
        let s = sequence(2, vec![1, 2, 1]);
        let dir = tempfile::tempdir()?;
        let path = dir.path().join("walk.gif");
        let data = bytes(animation::encode(&s, &images, 3, path.to_str())?)?;
        let mut opts = gif::DecodeOptions::new();
        opts.set_color_output(gif::ColorOutput::RGBA);
        let mut gif = opts.read_info(&data[..])?;
        assert_eq!(
            (gif.width(), gif.height(), gif.repeat()),
            (6, 3, gif::Repeat::Infinite)
        );
        for (i, delay) in [8, 9, 8].into_iter().enumerate() {
            let f = gif.read_next_frame()?.unwrap();
            assert_eq!(
                (f.delay, f.dispose),
                (delay, gif::DisposalMethod::Background)
            );
            for (x, &pixel) in f.buffer.as_chunks::<4>().0.iter().enumerate() {
                assert_eq!(pixel, if x % 6 < 3 && i != 1 { red } else { [0; 4] });
            }
        }
        assert!(gif.read_next_frame()?.is_none());
        assert!(animation::encode(&s, &images, 1, path.to_str()).is_err());
        assert_eq!(std::fs::read(&path)?, data);
        assert!(animation::encode(&s, &images, 1, path.with_extension("png").to_str()).is_err());
        Ok(())
    }
    #[test]
    fn mismatched_panels_include_both_tails() {
        let mut a = RgbaImage::new(65535, 1);
        let mut b = RgbaImage::new(1, 65535);
        a.put_pixel(65534, 0, Rgba([255; 4]));
        b.put_pixel(0, 65534, Rgba([255; 4]));
        let mut hits = vec![];
        let d = difference(&a, &b, |x, y, _| hits.push((x, y)));
        assert_eq!((d.union, d.removed, d.added), (2, 1, 1));
        assert_eq!(hits, [(65534, 0), (0, 65534)]);
    }

    #[test]
    fn frame_delta() -> Result<()> {
        let mut a = RgbaImage::new(4, 1);
        let mut b = a.clone();
        let m = measure(&a);
        assert!(m.center.is_none() && m.visible == 0 && m.bounds.0.is_none());
        let solid = Rgba([10, 20, 30, 255]);
        a.put_pixel(0, 0, Rgba([255, 10, 20, 0]));
        a.put_pixel(1, 0, solid);
        a.put_pixel(2, 0, Rgba([10, 20, 30, 128]));
        b.put_pixel(2, 0, solid);
        b.put_pixel(3, 0, solid);
        let d = difference(&a, &b, |_, _, _| {});
        assert_eq!(
            (d.added, d.removed, d.recolored, d.union, d.ratio()),
            (1, 1, 1, 3, 1.0)
        );
        let data = bytes(compare(&sequence(4, vec![1, 2]), &[a, b], 2)?)?;
        let mask = image::load_from_memory(&data)?.into_rgba8();
        for (i, c) in [
            [0; 4],
            [244, 66, 90, 255],
            [255, 194, 38, 255],
            [32, 206, 114, 255],
        ]
        .into_iter()
        .enumerate()
        {
            assert_eq!(mask.get_pixel(i as u32 * 2 + 1, 1).0, c);
        }
        Ok(())
    }
}
