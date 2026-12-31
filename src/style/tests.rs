use super::*;
use image::Rgba;

fn tile(w: u32, h: u32) -> RgbaImage {
    RgbaImage::from_fn(w, h, |x, y| {
        if x == 0 || y == 0 || x + 1 == w || y + 1 == h {
            Rgba([42, 22, 13, 0])
        } else if x == 1 || y == 1 || x + 2 == w || y + 2 == h {
            Rgba([5, 6, 7, 255])
        } else {
            Rgba([255, 255, 255, 255])
        }
    })
}

#[test]
fn learned_profile_round_trips_without_inventing_colors() -> Result<()> {
    let a = tile(9, 11);
    let mut b = a.clone();
    b.put_pixel(3, 3, Rgba([0, 0, 255, 128]));
    b.put_pixel(1, 2, Rgba([0, 0, 255, 255]));
    let images = [a, b, RgbaImage::new(9, 11)];
    let result = derive(&[2, 4, 5], &images)?;
    let learned = &result["profile"];
    assert_eq!(learned["outlineColor"], "#050607");
    assert_eq!(learned["palette"], json!(["#0000FF", "#050607", "#FFFFFF"]));
    assert_eq!(learned["padding"], 1);
    assert_eq!(learned["maxColors"], 3);
    assert_eq!(learned["hardAlpha"], false);
    assert_eq!(result["emptyFrames"], 1);
    let rules = Rules::parse(serde_json::from_str(&learned.to_string())?)?;
    assert_eq!(rules.check("ref", &[2, 4, 5], &images)["issueCount"], 0);
    let other = RgbaImage::from_pixel(9, 11, Rgba([0, 0, 0, 255]));
    assert!(
        derive(&[1, 2], &[images[0].clone(), other])?["profile"]
            .get("outlineColor")
            .is_none()
    );
    assert!(derive(&[1], &[RgbaImage::new(1, 1)]).is_err());
    let many = RgbaImage::from_fn(257, 1, |x, _| Rgba([x as u8, (x >> 8) as u8, 0, 255]));
    assert!(derive(&[1], &[many]).is_err());
    Ok(())
}

#[test]
fn rim_and_cleanup_use_source_neighbors_and_protect_alpha() -> Result<()> {
    let mut a = tile(11, 11);
    a.put_pixel(5, 5, Rgba([0; 4]));
    a.put_pixel(5, 7, Rgba([255, 255, 255, 128]));
    let rules = Rules::parse(json!({"outlineColor":"#123456","outlineWidth":2}))?;
    let (out, meta) = rules.correct(&a, &json!(["outline"]), 1, Strategy::Repair)?;
    assert_eq!(out.get_pixel(5, 7).0, [18, 52, 86, 128]);
    assert_eq!(out.get_pixel(3, 3), a.get_pixel(3, 3));
    assert_eq!(out.get_pixel(5, 5).0, [0; 4]);
    assert_eq!(meta["remainingIssues"], json!([]));
    assert_eq!(
        rules
            .correct(&out, &json!(["outline"]), 1, Strategy::Repair)?
            .1["changedPixels"],
        0
    );
    let mut sparse = RgbaImage::new(5, 5);
    sparse.put_pixel(0, 0, Rgba([1, 0, 0, 150]));
    assert!(
        rules
            .correct(&sparse, &json!(["isolated"]), 1, Strategy::Normalize)
            .is_err()
    );
    sparse.put_pixel(1, 1, Rgba([1, 0, 0, 255]));
    sparse.put_pixel(4, 4, Rgba([1, 0, 0, 255]));
    let palette = Rules::parse(json!({"palette":["#020000","#000000"],"hardAlpha":true}))?;
    let (out, meta) = palette.correct(
        &sparse,
        &json!(["isolated", "palette"]),
        3,
        Strategy::Normalize,
    )?;
    assert_eq!(out.get_pixel(0, 0).0, [0, 0, 0, 150]);
    assert_eq!(out.get_pixel(4, 4).0, [0; 4]);
    assert_eq!(meta["remainingIssues"][0]["rule"], "hardAlpha");
    assert_eq!(meta["removedPixels"], 1);
    assert!(
        palette
            .correct(&sparse, &json!(["outline"]), 3, Strategy::Repair)
            .is_err()
    );
    assert!(
        rules
            .correct(&sparse, &json!(["palette"]), 3, Strategy::Repair)
            .is_err()
    );
    Ok(())
}

#[test]
fn repair_preserves_learned_detail_and_exposes_new_violations() -> Result<()> {
    let mut sample = RgbaImage::new(12, 12);
    for x in 2..8 {
        sample.put_pixel(x, 4, Rgba([5, 6, 7, 255]));
    }
    sample.put_pixel(8, 4, Rgba([255; 4]));
    sample.put_pixel(8, 8, Rgba([255; 4]));
    let fixes = json!(["isolated", "outline", "palette"]);
    let learned = Rules::parse(derive(&[1], std::slice::from_ref(&sample))?["profile"].take())?;
    let (out, meta) = learned.correct(&sample, &fixes, 1, Strategy::Repair)?;
    assert_eq!(out, sample);
    assert_eq!(meta["changedPixels"], 0);
    let (_, meta) = learned.correct(&sample, &fixes, 1, Strategy::Normalize)?;
    assert_eq!(meta["changedPixels"], 2);
    assert_eq!(meta["newViolations"], json!(["maxAspect"]));
    let rules = Rules::parse(json!({"maxIsolated":0,"maxAspect":2}))?;
    let (_, meta) = rules.correct(&sample, &json!(["isolated"]), 1, Strategy::Repair)?;
    assert_eq!(meta["canExport"], false);
    sample.put_pixel(1, 9, Rgba([255; 4]));
    let (out, meta) = learned.correct(&sample, &json!(["isolated"]), 1, Strategy::Repair)?;
    assert_eq!(out, sample);
    assert!(meta["warning"].is_string());
    Ok(())
}

#[test]
fn composable_repairs_preserve_the_remaining_rim_accent() -> Result<()> {
    for (fix, x, y, extra) in [("isolated", 7, 7, 255), ("palette", 5, 1, 10)] {
        let mut art = RgbaImage::new(8, 8);
        for i in 1..4 {
            art.put_pixel(i, 1, Rgba([0, 0, 0, 255]));
        }
        art.put_pixel(4, 1, Rgba([255; 4]));
        art.put_pixel(x, y, Rgba([extra, extra, extra, 255]));
        let rules = Rules::parse(json!({"maxIsolated":0,"outlineColor":"#000000",
            "minOutlineCoverage":0.75,"palette":["#000000","#FFFFFF"]}))?;
        let (single, _) = rules.correct(&art, &json!([fix]), 1, Strategy::Repair)?;
        for fixes in [json!(["outline", fix]), json!([fix, "outline"])] {
            let (result, meta) = rules.correct(&art, &fixes, 1, Strategy::Repair)?;
            assert_eq!(result, single);
            assert_eq!(result.get_pixel(4, 1).0, [255; 4]);
            assert_eq!(meta["changedPixels"], 1);
            assert_eq!(meta["remainingIssues"], json!([]));
            let (normalized, _) = rules.correct(&art, &fixes, 1, Strategy::Normalize)?;
            assert_eq!(normalized.get_pixel(4, 1).0, [0, 0, 0, 255]);
        }
    }
    Ok(())
}

#[test]
fn repair_distinguishes_regression_from_persistent_or_improving_issues() -> Result<()> {
    let mut art = RgbaImage::new(8, 8);
    for x in 1..=5 {
        art.put_pixel(x, 1, Rgba([255; 4]));
    }
    art.put_pixel(7, 4, Rgba([255; 4]));
    for (key, limit, worse) in [("maxAspect", 1.5, true), ("minAspect", 6., false)] {
        let rules = Rules::parse(json!({"maxIsolated":0,key:limit,"width":10}))?;
        let (_, meta) = rules.correct(&art, &json!(["isolated"]), 1, Strategy::Repair)?;
        assert_eq!(meta["newViolations"], json!([]));
        assert_eq!(
            meta["worsenedViolations"],
            if worse { json!([key]) } else { json!([]) }
        );
        assert_eq!(meta["canExport"], !worse);
    }
    let mut tall = RgbaImage::new(8, 8);
    for (x, y, p) in frames::visible_pixels(&art) {
        tall.put_pixel(y, x, *p);
    }
    let rules = Rules::parse(json!({"maxIsolated":0,"minAspect":0.7}))?;
    let (_, meta) = rules.correct(&tall, &json!(["isolated"]), 1, Strategy::Repair)?;
    assert_eq!(meta["worsenedViolations"], json!(["minAspect"]));
    assert_eq!(meta["canExport"], false);
    Ok(())
}

#[test]
fn excess_color_regressions_are_not_hidden_by_histogram_limit() -> Result<()> {
    let image = RgbaImage::from_fn(260, 3, |x, _| {
        let x = x.clamp(1, 258);
        Rgba([x as u8, (x >> 8) as u8, 0, 255])
    });
    let rules = Rules::parse(json!({"maxColors":256,"outlineColor":"#ffffff"}))?;
    let (_, meta) = rules.correct(&image, &json!(["outline"]), 1, Strategy::Repair)?;
    assert_eq!(meta["worsenedViolations"], json!(["maxColors"]));
    assert_eq!(meta["canExport"], false);
    Ok(())
}

#[test]
fn preview_binds_source_even_when_output_is_identical() -> Result<()> {
    let rules = Rules::parse(json!({"palette":["#FFFFFF"]}))?;
    let mut im = tile(7, 7);
    let id = |im: &RgbaImage, doc: u32, frame: u32, scale: u32| -> Result<Value> {
        Ok(rules
            .plan(
                im,
                frame,
                &json!({"fixes":["palette"],"scale":scale}),
                json!(doc),
            )?
            .1["previewId"]
            .take())
    };
    let original = id(&im, 1, 1, 1)?;
    assert_eq!(original, id(&im, 1, 1, 8)?);
    assert_ne!(original, id(&im, 1, 2, 1)?);
    assert_ne!(original, id(&im, 2, 1, 1)?);
    im.put_pixel(1, 1, Rgba([1, 1, 1, 255]));
    assert_ne!(original, id(&im, 1, 1, 1)?);
    Ok(())
}

#[test]
fn reject_duplicate_or_trailing_profile_data() -> Result<()> {
    let dir = tempfile::tempdir()?;
    let file = dir.path().join("rules.json");
    for raw in [
        r##"{"palette":["#EEEEEE"],"palette":["#FFFFFF"]}"##,
        r#"{"maxIsolated":1,"max\u0049solated":0}"#,
        r#"{"width":12} {}"#,
    ] {
        std::fs::write(&file, raw)?;
        assert!(Rules::read(&json!({"file":file})).is_err());
    }
    Ok(())
}

#[test]
fn style_rule_errors_are_explicit() -> Result<()> {
    for spec in [
        json!({"outlineWidth":1}),
        json!({"outlineWidth":5,"outlineColor":"#FFFFFF"}),
        json!({"minAspect":2,"maxAspect":1}),
        json!({"minOutlineCoverage":0.5}),
        json!({"outlineColor":"#ff0000","palette":["#000000"]}),
        json!({"maxTones":0}),
    ] {
        assert!(Rules::parse(spec).is_err());
    }
    let rules = Rules::parse(
        json!({"maxTones":1,"maxIsolated":0,"minAspect":1.1,"outlineColor":"#000000"}),
    )?;
    let mut image = tile(7, 9);
    image.put_pixel(5, 1, Rgba([0; 4]));
    image.put_pixel(6, 0, Rgba([0, 0, 0, 255]));
    let report = rules.check("x", &[7], &[image]);
    let mut names = report["issues"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v["rule"].as_str().unwrap())
        .collect::<Vec<_>>();
    names.sort();
    assert_eq!(
        names,
        ["maxIsolated", "maxTones", "minAspect", "outlineColor"]
    );
    Ok(())
}
