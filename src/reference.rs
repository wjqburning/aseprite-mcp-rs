use super::*;
#[test]
fn portable_command_topics() -> Result<()> {
    let (topic, _) = DOCS
        .iter()
        .find(|(key, _)| key.starts_with("command/"))
        .unwrap();
    assert!(DOCS.iter().all(|(key, _)| !key.contains('\\')));
    lookup("api_docs", &json!({"topic":topic}))?;
    lookup(
        "api_docs",
        &json!({"topic":topic.trim_start_matches("command/")}),
    )?;
    Ok(())
}
const DOCS: &[(&str, &str)] = include!(concat!(env!("OUT_DIR"), "/docs.rs"));
pub fn lookup(name: &str, args: &Value) -> Result<Reply> {
    match name {
        "api_docs" => {
            let q = args["topic"].as_str().unwrap_or("").to_lowercase();
            let q = q.strip_suffix(".md").unwrap_or(&q).replace('.', "_");
            if q.is_empty() {
                return Ok(text(json!(
                    DOCS.iter().map(|(k, _)| *k).collect::<Vec<_>>().join("\n")
                )));
            }
            let (_, doc) = DOCS
                .iter()
                .find(|(k, _)| {
                    k.eq_ignore_ascii_case(&q) || k.eq_ignore_ascii_case(&format!("command/{q}"))
                })
                .with_context(|| format!("unknown API topic {q:?}"))?;
            Ok(text(json!(doc)))
        }
        "list_preferences" => {
            let mut groups: serde_json::Map<String, Value> =
                serde_json::from_str(include_str!("../data/preferences.json"))?;
            if let Some(s) = args["section"].as_str() {
                return Ok(text(
                    groups
                        .remove(s)
                        .with_context(|| format!("unknown section {s:?}"))?,
                ));
            }
            for v in groups.values_mut() {
                *v = json!(
                    v.as_object()
                        .context("invalid preference group")?
                        .keys()
                        .collect::<Vec<_>>()
                );
            }
            Ok(text(Value::Object(groups)))
        }
        _ => {
            let commands: Vec<Value> = serde_json::from_str(include_str!("../data/commands.json"))?;
            let q = args["query"].as_str().unwrap_or("").to_lowercase();
            let mut lines = Vec::new();
            for c in commands {
                let name = c["name"].as_str().context("missing command name")?;
                let desc = c["description"].as_str().unwrap_or("");
                if !format!("{name} {desc}").to_lowercase().contains(&q) {
                    continue;
                }
                let mut params = Vec::new();
                for p in c["params"]
                    .as_array()
                    .context("invalid command parameters")?
                {
                    let mut s = format!(
                        "{}:{}",
                        p["name"].as_str().unwrap_or(""),
                        p["type"].as_str().unwrap_or("")
                    );
                    if let Some(default) = p["default"].as_str().filter(|s| !s.is_empty()) {
                        s.push('=');
                        s.push_str(default)
                    }
                    params.push(s);
                }
                let mut line = format!("{name}({})", params.join(", "));
                if c["requiresUI"] == true {
                    line += " [GUI only]"
                }
                if !desc.is_empty() {
                    line += " - ";
                    line += desc
                }
                lines.push(line)
            }
            if lines.is_empty() {
                lines.push("No matching commands".into())
            }
            Ok(text(json!(lines.join("\n"))))
        }
    }
}
