use super::*;
use std::collections::BTreeMap;

pub(super) type Rgb = [u8; 3];

pub(super) fn rgb(p: &image::Rgba<u8>) -> Rgb {
    [p[0], p[1], p[2]]
}
pub(super) fn hex([r, g, b]: Rgb) -> String {
    format!("#{r:02X}{g:02X}{b:02X}")
}

// The first layer borders transparency along a side. The next layers use
// Manhattan distance, including the edges of transparent holes.
pub(super) fn rim(im: &RgbaImage, x: u32, y: u32, edges: u32, width: u32) -> bool {
    if edges > 0 {
        return true;
    }
    for radius in 2..=width as i32 {
        for dx in -radius..=radius {
            let dy = radius - dx.abs();
            for dy in [dy, -dy] {
                if im
                    .get_pixel_checked(x.wrapping_add_signed(dx), y.wrapping_add_signed(dy))
                    .is_none_or(|p| p[3] == 0)
                {
                    return true;
                }
            }
        }
    }
    false
}

#[derive(Default)]
pub(super) struct Sample {
    pub visible: u32,
    pub bounds: frames::Bounds,
    pub partial: u32,
    pub isolated: u32,
    pub tones: BTreeSet<u8>,
    pub colors: BTreeSet<Rgb>,
    pub extra: BTreeSet<Rgb>,
    pub off_palette: u32,
    pub rim_pixels: u32,
    pub matches: u32,
    perimeter: u32,
    edge_colors: BTreeMap<Rgb, u32>,
}

impl Sample {
    pub fn capture(im: &RgbaImage, rules: Option<&Rules>) -> Self {
        let mut s = Self::default();
        let width = rules.map_or(1, |r| r.width);
        for (x, y, p) in frames::visible_pixels(im) {
            let color = rgb(p);
            let [r, g, b] = color.map(u32::from);
            s.tones
                .insert(((299 * r + 587 * g + 114 * b + 500) / 1000) as u8);
            s.visible += 1;
            s.bounds.include(x, y);
            s.partial += u32::from(p[3] != 255);
            let (edges, isolated) = frames::neighborhood(im, x, y);
            s.isolated += u32::from(isolated);
            s.perimeter += edges;
            // Preserve exact counts through 256 colors. Never allocate an
            // unbounded histogram or guess a palette for photographic input.
            if s.colors.len() <= 256 {
                s.colors.insert(color);
            }
            if let Some(r) = rules
                && !r.palette.is_empty()
                && !r.palette.contains(&color)
            {
                s.off_palette += 1;
                if s.extra.len() < 17 {
                    s.extra.insert(color);
                }
            }
            if rim(im, x, y, edges, width) {
                s.rim_pixels += 1;
                if let Some(r) = rules {
                    s.matches += u32::from(r.outline == Some(color));
                } else if s.edge_colors.len() <= 256 {
                    *s.edge_colors.entry(color).or_default() += 1;
                }
            }
        }
        s
    }
    pub fn color_count(&self, image: &RgbaImage) -> usize {
        if self.colors.len() <= 256 {
            return self.colors.len();
        }
        // Comparing two violations needs exact counts beyond the histogram
        // limit. One bit per RGB value bounds this exceptional case at 2 MiB.
        let mut bits = vec![0u64; 1 << 18];
        for (_, _, pixel) in frames::visible_pixels(image) {
            let [r, g, b] = rgb(pixel);
            let index = u32::from_be_bytes([0, r, g, b]) as usize;
            bits[index / 64] |= 1 << (index % 64);
        }
        bits.iter().map(|v| v.count_ones() as usize).sum()
    }
    fn dominant(&self) -> Option<(Rgb, f64)> {
        if self.edge_colors.len() > 256 {
            return None;
        }
        self.edge_colors
            .iter()
            .max_by_key(|(_, count)| **count)
            .map(|(&c, &n)| (c, f64::from(n) / f64::from(self.rim_pixels)))
    }
    pub fn summary(&self, im: &RgbaImage) -> Value {
        json!({"width":im.width(),"height":im.height(),"bounds":self.bounds.rect(),
            "aspect":self.bounds.aspect(),"visiblePixels":self.visible,"partialPixels":self.partial,
            "isolatedPixels":self.isolated,"tones":self.tones.len(),"perimeter":self.perimeter,
            "colorCount":self.colors.len(),"lowerBound":self.colors.len()>256,
            "rimPixels":self.rim_pixels,"dominantRim":self.dominant().map(|(c,ratio)|json!({"color":hex(c),"fraction":ratio}))})
    }
}

pub(crate) fn describe(im: &RgbaImage) -> Value {
    Sample::capture(im, None).summary(im)
}

pub(crate) fn derive(frames: &[u32], images: &[RgbaImage]) -> Result<Value> {
    let first = images.first().context("no reference frames")?;
    let mut palette = BTreeSet::new();
    let mut samples = Vec::new();
    let mut measurements = Vec::new();
    for (&frame, im) in frames.iter().zip(images) {
        let s = Sample::capture(im, None);
        palette.extend(s.colors.iter().copied());
        ensure!(
            palette.len() <= 256,
            "Reference exceeds 256 RGB colors at frame {frame}. Select fewer frames or simplify the reference."
        );
        let mut data = s.summary(im);
        data["frame"] = json!(frame);
        measurements.push(data);
        if s.visible > 0 {
            samples.push(s)
        }
    }
    ensure!(
        !samples.is_empty(),
        "Cannot infer a style from empty frames"
    );
    let mut spec = json!({
        "width":first.width(),"height":first.height(),
        "palette":palette.into_iter().map(hex).collect::<Vec<_>>(),
        "maxColors":samples.iter().map(|s|s.colors.len()).max(),
        "maxIsolated":samples.iter().map(|s|s.isolated).max(),
        "hardAlpha":samples.iter().all(|s|s.partial==0),
        "maxTones":samples.iter().map(|s|s.tones.len()).max(),
        "padding":samples.iter().filter_map(|s|s.bounds.margin(first)).min()
    });
    // Store outward-rounded limits so the reference still passes after JSON
    // number conversion by clients with different float representations.
    let aspects = samples.iter().filter_map(|s| s.bounds.aspect());
    let min = aspects.clone().fold(f64::INFINITY, f64::min);
    let max = aspects.fold(0., f64::max);
    spec["minAspect"] = json!((min * 1e6).floor() / 1e6);
    spec["maxAspect"] = json!((max * 1e6).ceil() / 1e6);
    // Only suggest a rim if the same RGB is a strict majority in every pose.
    if let Some((color, _)) = samples[0].dominant() {
        let weakest = samples
            .iter()
            .map(|s| {
                s.dominant()
                    .filter(|(c, _)| *c == color)
                    .map_or(0., |(_, v)| v)
            })
            .fold(1., f64::min);
        if weakest > 0.5 {
            spec["outlineColor"] = json!(hex(color));
            spec["minOutlineCoverage"] = json!((weakest * 1e6).floor() / 1e6);
        }
    }
    Catalog::validate(&schema(), &spec)?;
    Ok(
        json!({"profile":spec,"measurements":measurements,"emptyFrames":images.len()-samples.len(),
        "review":"Observed limits only. Review pose range and rim color before reuse. A solid fill may dominate the rim."}),
    )
}
