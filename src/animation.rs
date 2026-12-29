use super::*;
use frames::Sequence;
use image::RgbaImage;
use std::{io::Write, path::Path};

// Reserve index 0 for transparency. Keep exact colors unless they exceed
// the GIF palette, then use the same 6x6x6 color cube across quantized frames.
fn indexed(im: &RgbaImage, scale: u32) -> Result<(gif::Frame<'static>, bool)> {
    let w = u16::try_from(im.width() * scale)?;
    let h = u16::try_from(im.height() * scale)?;
    let mut palette = vec![0, 0, 0];
    let mut ids = HashMap::new();
    let mut quantized = false;
    for p in im.pixels().filter(|p| p[3] >= 128) {
        let rgb = [p[0], p[1], p[2]];
        if ids.contains_key(&rgb) {
            continue;
        }
        if ids.len() == 255 {
            quantized = true;
            palette.truncate(3);
            for i in 0..216 {
                palette.extend([i / 36 * 51, i / 6 % 6 * 51, i % 6 * 51])
            }
            break;
        }
        ids.insert(rgb, (ids.len() + 1) as u8);
        palette.extend(rgb);
    }
    let bin = |v: u8| ((u16::from(v) + 25) / 51) as u8;
    let mut pixels = Vec::with_capacity(usize::from(w) * usize::from(h));
    for row in im.rows() {
        let start = pixels.len();
        for p in row {
            let id = if p[3] < 128 {
                0
            } else if quantized {
                1 + 36 * bin(p[0]) + 6 * bin(p[1]) + bin(p[2])
            } else {
                ids[&[p[0], p[1], p[2]]]
            };
            pixels.extend(std::iter::repeat_n(id, scale as usize));
        }
        for _ in 1..scale {
            pixels.extend_from_within(start..start + usize::from(w));
        }
    }
    let mut frame = gif::Frame::from_palette_pixels(w, h, pixels, palette, Some(0));
    frame.dispose = gif::DisposalMethod::Background;
    Ok((frame, quantized))
}

pub fn encode(s: &Sequence, images: &[RgbaImage], scale: u32, path: Option<&str>) -> Result<Reply> {
    let w = u16::try_from(s.width * scale).context("GIF width exceeds 65535")?;
    let h = u16::try_from(s.height * scale).context("GIF height exceeds 65535")?;
    let mut encoder = gif::Encoder::new(Vec::new(), w, h, &[])?;
    encoder.set_repeat(gif::Repeat::Infinite)?;
    let (mut elapsed, mut sent) = (0u64, 0u64);
    let mut quantized = false;
    let mut delays = Vec::new();
    for (im, &ms) in images.iter().zip(&s.durations_ms) {
        elapsed += u64::from(ms);
        // Round the cumulative timeline to avoid accumulating per-frame drift.
        let delay = ((elapsed + 5) / 10).saturating_sub(sent).max(1);
        let (mut frame, q) = indexed(im, scale)?;
        frame.delay = u16::try_from(delay).context("GIF frame exceeds 655350 ms")?;
        encoder.write_frame(&frame)?;
        quantized |= q;
        sent += delay;
        delays.push(delay * 10);
    }
    let bytes = encoder.into_inner()?;
    let mut meta = json!({"frames":s.frames,"durationsMs":s.durations_ms,"encodedDurationsMs":delays,"totalDurationMs":elapsed,"scale":scale,"width":w,"height":h,"quantized":quantized});
    if let Some(path) = path {
        let file = Path::new(path);
        ensure!(
            file.extension()
                .is_some_and(|e| e.eq_ignore_ascii_case("gif")),
            "expected a new .gif output path"
        );
        let mut tmp =
            tempfile::NamedTempFile::new_in(file.parent().context("missing GIF directory")?)?;
        tmp.write_all(&bytes)?;
        tmp.persist_noclobber(file).map_err(|err| {
            if err.error.kind() == std::io::ErrorKind::AlreadyExists {
                anyhow::anyhow!("file exists: {path}")
            } else {
                err.error.into()
            }
        })?;
        meta["file"] = json!(path);
    }
    Ok(media(meta, "image/gif", &bytes))
}

#[test]
fn opaque_quantized_colors() -> Result<()> {
    let a = RgbaImage::from_fn(256, 1, |x, _| image::Rgba([x as u8, 0, 0, 255]));
    let (f, quantized) = indexed(&a, 1)?;
    assert!(quantized && f.palette.unwrap().len() <= 256 * 3);
    assert!(!f.buffer.contains(&0));
    Ok(())
}
