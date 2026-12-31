mod animation;
mod bridge;
mod editor;
mod frames;
mod metadata;
mod output;
mod reference;
mod requests;
mod session;
mod skills;
mod style;
#[cfg(windows)]
mod windows;
mod writes;

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use editor::Editor;
use rmcp::{ErrorData, RoleServer, ServerHandler, ServiceExt, model::*, service::RequestContext};
use serde_json::{Value, json};
use std::{collections::HashMap, sync::Arc, time::Duration};
use tokio::sync::Mutex;

type Reply = CallToolResult;
fn failure(e: anyhow::Error) -> Reply {
    Reply::error(vec![ContentBlock::text(format!("{e:#}"))])
}
fn text(v: Value) -> Reply {
    let s = match v {
        Value::String(s) => s,
        v => v.to_string(),
    };
    Reply::success(vec![ContentBlock::text(s)])
}
fn media(meta: Value, mime: &str, data: &[u8]) -> Reply {
    Reply::success(vec![
        ContentBlock::image(STANDARD.encode(data), mime),
        ContentBlock::text(meta.to_string()),
    ])
}
fn decode(raw: &[u8]) -> Result<Value> {
    let v: Value = serde_json::from_slice(raw).context("invalid Aseprite reply")?;
    check_reply(v)
}
fn check_reply(v: Value) -> Result<Value> {
    ensure!(
        v["ok"] == true,
        "Aseprite: {} (output: {})",
        v["error"].as_str().unwrap_or("unknown error"),
        v["output"]
    );
    ensure!(v["warning"].is_null(), "Aseprite: {}", v["warning"]);
    Ok(v)
}
fn present(mut v: Value) -> Reply {
    if ["output", "saved", "warning", "recoveryWarning"]
        .iter()
        .any(|k| !v[k].is_null())
    {
        if let Some(o) = v.as_object_mut() {
            o.remove("ok");
        }
        text(v)
    } else {
        text(v["result"].take())
    }
}
struct Catalog {
    tools: Vec<Tool>,
    handlers: HashMap<String, String>,
}
impl Catalog {
    fn new() -> Result<Self> {
        let mut tools: Vec<Tool> = serde_json::from_str(include_str!("../tools.json"))?;
        let feedback: Value = serde_json::from_str(include_str!("../data/feedback.json"))?;
        let mut names = std::collections::HashSet::new();
        let mut handlers = HashMap::new();
        for t in &mut tools {
            if let Some(hint) = &mut t.annotations {
                hint.idempotent_hint
                    .get_or_insert(hint.read_only_hint == Some(true));
            }
            ensure!(names.insert(t.name.clone()), "duplicate tool {}", t.name);
            // Keep dispatch metadata local. Only the public names belong in tools/list.
            let schema = std::sync::Arc::make_mut(&mut t.input_schema);
            let fields = &mut schema["properties"];
            if t.name == "get_status"
                || t.annotations.as_ref().and_then(|h| h.read_only_hint) == Some(false)
            {
                let help = if t.name == "get_status" {
                    "Look up one request instead of editor status. Unknown requires checking the target."
                } else {
                    "Unique write ID. Identical retries on this server are suppressed for 10 minutes. Query with get_status."
                };
                fields["requestId"] = json!({"type":"string","pattern":"^[A-Za-z0-9_-][A-Za-z0-9_.:-]{0,95}$","description":help});
            }
            if fields.get("feedback").is_some()
                || matches!(
                    t.name.as_ref(),
                    "undo_redo" | "save_sprite" | "close_sprite"
                )
            {
                fields["expectedRevision"] = json!({"type":"string","minLength":1,"maxLength":160,"description":"Live only. Pass revision from inspect_sprite.info and a numeric sprite ID to reject stale edits."});
                fields["expectedContext"] = json!({"type":"string","minLength":1,"maxLength":256,"description":"With expectedRevision, also check the active sprite, layer and frame from contextRevision."});
            }
            // Clients receive self-contained schemas, even when offline.
            if let Some(field) = schema["properties"].get_mut("feedback") {
                ensure!(
                    field["$ref"] == "data/feedback.json",
                    "unexpected feedback schema"
                );
                *field = feedback.clone();
            }
            let session_capable = schema["properties"]["backend"]["enum"]
                .as_array()
                .is_some_and(|modes| modes.iter().any(|mode| mode == "session"));
            if let Some(op) = schema["properties"].get_mut("operation") {
                for arm in op["anyOf"]
                    .as_array_mut()
                    .context("missing operation variants")?
                {
                    let handler = arm
                        .as_object_mut()
                        .context("expected variant")?
                        .remove("x-handler")
                        .context("missing operation handler")?;
                    if handler == "save_style" {
                        ensure!(
                            arm["properties"]["profile"]["$ref"] == "data/style.json",
                            "unexpected style schema"
                        );
                        arm["properties"]["profile"] = style::schema();
                    }
                    if session_capable
                        && let Some(hint) =
                            session::operation_hint(handler.as_str().context("invalid handler")?)
                    {
                        let description = arm["description"].as_str().unwrap_or_default();
                        arm["description"] = json!(format!("{description} {hint}"));
                    }
                    let kind = arm["properties"]["kind"]["enum"][0]
                        .as_str()
                        .context("missing kind")?;
                    let key = format!("{}.{kind}", t.name);
                    ensure!(
                        handlers
                            .insert(key.clone(), serde_json::from_value(handler)?)
                            .is_none(),
                        "duplicate operation {key}"
                    );
                }
            } else if let Some(handler) = schema.remove("x-handler") {
                handlers.insert(t.name.to_string(), serde_json::from_value(handler)?);
            }
        }
        Ok(Self { tools, handlers })
    }
    // Profiles narrow discovery and dispatch together. They are not a sandbox.
    fn select(&mut self, profile: &str) -> Result<Vec<String>> {
        let groups = profile.split(',').map(str::trim).collect::<Vec<_>>();
        let mut enabled = vec![
            "get_status",
            "prepare_editor",
            "inspect_editor",
            "create_sprite",
            "open_sprite",
            "close_sprite",
            "save_sprite",
            "undo_redo",
            "inspect_sprite",
            "inspect_metadata",
            "manage_snapshots",
            "analyze_frames",
            "preview",
        ];
        for group in groups {
            match group {
                "all" if profile == "all" => return Ok(Vec::new()),
                "base" => (),
                "drawing" => enabled.extend([
                    "apply_batch",
                    "draw",
                    "edit_canvas",
                    "edit_layers",
                    "edit_cels",
                    "edit_colors",
                    "set_selection",
                    "edit_selection",
                    "edit_palette",
                    "remove_content",
                    "edit_metadata",
                ]),
                "animation" => enabled.extend([
                    "apply_batch",
                    "edit_frames",
                    "edit_cels",
                    "edit_animation",
                    "edit_animation_tracks",
                    "edit_tags_and_slices",
                    "edit_layers",
                    "draw",
                    "preview_scene",
                ]),
                "export" => enabled.extend(["export_assets", "export_paper2d", "preview_scene"]),
                _ => anyhow::bail!(
                    "Invalid --tools profile: {profile}. Use all or a comma-separated selection of base,drawing,animation,export"
                ),
            }
        }
        let mut hidden = Vec::new();
        self.tools.retain_mut(|tool| {
            if !enabled.contains(&tool.name.as_ref()) {
                hidden.push(tool.name.to_string());
                return false;
            }
            if tool.name == "apply_batch" {
                let schema = Arc::make_mut(&mut tool.input_schema);
                schema["properties"]["operations"]["items"]["properties"]["tool"]["enum"]
                    .as_array_mut()
                    .expect("batch allowlist")
                    .retain(|v| {
                        v.as_str()
                            .and_then(|k| k.split_once('.'))
                            .is_some_and(|(name, _)| enabled.contains(&name))
                    });
            }
            true
        });
        Ok(hidden)
    }

    fn variants(tool: &Tool) -> Option<&[Value]> {
        tool.input_schema["properties"]["operation"]["anyOf"]
            .as_array()
            .map(Vec::as_slice)
    }

    fn matches(variant: &Value, kind: &str) -> bool {
        variant["properties"]["kind"]["enum"][0] == kind
    }

    fn validate(schema: &Value, args: &Value) -> Result<()> {
        // Compile on demand so idle sessions retain just the catalog.
        jsonschema::validator_for(schema)?
            .validate(args)
            .map_err(|e| anyhow::anyhow!("{:.300} at {}", e.to_string(), e.instance_path()))
    }

    fn read_only(&self, name: &str, args: &Value) -> bool {
        // Dispatch happens only after validation, including every nested step.
        let query = |tool: &str, fields: &Value| {
            if tool == "draw" && fields["measureOnly"] == true {
                return true;
            }
            self.tools
                .iter()
                .find(|t| t.name == tool)
                .and_then(|t| t.annotations.as_ref()?.read_only_hint)
                == Some(true)
        };
        if name == "apply_batch" {
            return args["operations"].as_array().is_some_and(|ops| {
                ops.iter().all(|op| {
                    op["tool"]
                        .as_str()
                        .and_then(|key| key.split_once('.'))
                        .is_some_and(|(group, _)| query(group, &op["args"]))
                })
            });
        }
        query(name, args)
    }

    fn validate_property(value: &Value) -> Result<()> {
        match value {
            Value::Null => {
                anyhow::bail!("null is not a storable property. Use delete to remove keys")
            }
            Value::Array(items) => {
                ensure!(
                    !items.is_empty(),
                    "empty property arrays lose their type in Aseprite"
                );
                items.iter().try_for_each(Self::validate_property)?;
            }
            Value::Object(map) => {
                for (key, item) in map {
                    Self::validate_property(item).with_context(|| format!("property {key}"))?;
                }
            }
            Value::Number(n) if !n.is_i64() => {
                // JSON integers outside i64/u64 reach us as rounded doubles.
                // Even i64::MIN - 1 rounds to the lower boundary. Only accept
                // that boundary as an exact integer, before ledger admission.
                ensure!(
                    n.is_f64() && n.as_f64().is_some_and(|v| v.abs() < -(i64::MIN as f64)),
                    "property integer exceeds signed 64-bit storage"
                );
            }
            _ => {}
        }
        Ok(())
    }

    fn resolve(&self, name: &str, mut args: Value) -> Result<(String, Value)> {
        let tool = self
            .tools
            .iter()
            .find(|t| t.name == name)
            .context("unknown tool")?;
        let mut schema = Value::Object((*tool.input_schema).clone());
        if let Some(variants) = Self::variants(tool) {
            // Validate just the chosen arm to report its precise field errors.
            let kind = args["operation"]["kind"]
                .as_str()
                .with_context(|| format!("{name} requires operation.kind"))?;
            let arm = variants
                .iter()
                .find(|v| Self::matches(v, kind))
                .with_context(|| format!("unknown operation.kind '{kind:.80}' for {name}"))?;
            schema["properties"]["operation"] = arm.clone();
            let key = format!("{name}.{kind}");
            Self::validate(&schema, &args).with_context(|| key.clone())?;
            let handler = self
                .handlers
                .get(&key)
                .context("missing operation handler")?
                .clone();
            let root = args.as_object_mut().context("expected object")?;
            let operation = root.remove("operation").context("missing operation")?;
            let Value::Object(mut fields) = operation else {
                anyhow::bail!("expected operation object")
            };
            fields.remove("kind");
            if let Some(props) = fields.get("properties") {
                Self::validate_property(props)?;
            }
            if handler == "properties"
                && let Some(values) = fields.get("values")
            {
                Self::validate_property(values)?;
            }
            root.extend(fields);
            return Ok((handler, args));
        }
        // A schema default is only a hint to clients. Send the same deadline
        // to the modal dialog and the bridge, even when the caller omits it.
        if name == "show_dialog"
            && let Some(fields) = args.as_object_mut()
        {
            fields
                .entry("timeoutSeconds")
                .or_insert_with(|| schema["properties"]["timeoutSeconds"]["default"].clone());
        }
        Self::validate(&schema, &args).with_context(|| name.to_owned())?;
        if name == "apply_batch" {
            for (i, op) in args["operations"]
                .as_array_mut()
                .context("missing operations")?
                .iter_mut()
                .enumerate()
            {
                let key = op["tool"].as_str().context("missing tool")?;
                let fields = &op["args"];
                for k in [
                    "kind",
                    "sprite",
                    "backend",
                    "save",
                    "fromSprite",
                    "feedback",
                ] {
                    ensure!(
                        fields.get(k).is_none(),
                        "step {} ({key}): {k} cannot override batch scope",
                        i + 1
                    );
                }
                // The batch enum restricts the allowed pairs. Resolve each through
                // its normal schema so e.g. edit_layers.add cannot take frame fields.
                let (group, kind) = key.split_once('.').context("expected tool.kind")?;
                let mut step = fields.clone();
                step["kind"] = json!(kind);
                let (handler, _) = self
                    .resolve(group, json!({"operation":step}))
                    .with_context(|| format!("step {} ({key})", i + 1))?;
                op["handler"] = json!(handler);
            }
        }
        Ok((
            self.handlers
                .get(name)
                .cloned()
                .unwrap_or_else(|| name.to_owned()),
            args,
        ))
    }
}
struct Server {
    catalog: Catalog,
    skills: skills::Skills,
    editor: Arc<Mutex<Editor>>,
    requests: Arc<Mutex<requests::Ledger>>,
}
impl ServerHandler for Server {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(ServerCapabilities::builder().enable_tools().enable_resources().enable_skills().build())
          .with_server_info(Implementation::new(env!("CARGO_PKG_NAME"),env!("CARGO_PKG_VERSION")))
          .with_instructions("For grouped tools put the short kind and its fields inside operation. Keep shared backend, sprite and save at the top level where listed. In apply_batch use a qualified step ID such as draw.pixels in tool and put its fields in args. Auto uses an attached editor, otherwise batch. Batch edits require a sprite file and save by default. Use live for GUI tabs. For persistent headless work open or create one blank sprite with backend=session. Pass its handle as sprite and backend=session on each call, then save_sprite and close_sprite. Coordinates are {x,y}, pixels are {x,y,color}. Frames and layers start at 1.")
    }
    async fn list_skills(
        &self,
        params: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<ListSkillsResult, ErrorData> {
        skills::first_page(params)?;
        Ok(self.skills.list())
    }
    async fn get_skill(
        &self,
        request: GetSkillRequestParams,
        _: RequestContext<RoleServer>,
    ) -> Result<GetSkillResult, ErrorData> {
        self.skills.get(&request.uri)
    }
    async fn list_resources(
        &self,
        params: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<ListResourcesResult, ErrorData> {
        skills::first_page(params)?;
        Ok(self.skills.resources())
    }
    async fn read_resource(
        &self,
        request: ReadResourceRequestParams,
        _: RequestContext<RoleServer>,
    ) -> Result<ReadResourceResponse, ErrorData> {
        self.skills.read(&request.uri)
    }
    fn get_tool(&self, name: &str) -> Option<Tool> {
        self.catalog.tools.iter().find(|t| t.name == name).cloned()
    }
    async fn list_tools(
        &self,
        _: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<ListToolsResult, ErrorData> {
        Ok(ListToolsResult::with_all_items(self.catalog.tools.clone()))
    }
    async fn call_tool(
        &self,
        request: CallToolRequestParams,
        ctx: RequestContext<RoleServer>,
    ) -> Result<CallToolResponse, ErrorData> {
        let args = Value::Object(request.arguments.unwrap_or_default());
        let (name, mut args) = self
            .catalog
            .resolve(&request.name, args)
            .map_err(|e| ErrorData::invalid_params(format!("{e:#}"), None))?;
        // Serialize the entire read/edit/save cycle, including the active canvas.
        let read_only = self.catalog.read_only(&request.name, &args);
        if args.get("feedback").is_some()
            && (read_only
                || (name == "selection_edit"
                    && matches!(
                        args["action"].as_str(),
                        Some("copy" | "copy_merged" | "new_sprite")
                    )))
        {
            return Err(ErrorData::invalid_params(
                "feedback requires an edit on the target sprite",
                None,
            ));
        }
        let tracking = args
            .as_object_mut()
            .unwrap()
            .remove("requestId")
            .and_then(|v| v.as_str().map(str::to_owned));
        if let Some(id) = &tracking {
            let mut ledger = self.requests.lock().await;
            if name == "status" {
                return Ok(text(ledger.query(id)).into());
            }
            match ledger.begin(id, &name, &args) {
                Ok(Some(reply)) => return Ok(reply.into()),
                Err(e) => return Ok(failure(e).into()),
                Ok(None) => {}
            }
        }

        // A reservation prevents duplicate dispatch, but waiting for the
        // editor must remain cancellable even when a receipt was requested.
        let editor = tokio::select! {
            biased;
            _ = ctx.ct.cancelled() => None,
            lock = self.editor.clone().lock_owned() => Some(lock),
        };
        let cancelled = || failure(anyhow::anyhow!("request cancelled before dispatch"));
        if let Some(id) = &tracking {
            let mut ledger = self.requests.lock().await;
            if editor.is_none() || ctx.ct.is_cancelled() {
                ledger.cancel(id);
                return Ok(cancelled().into());
            }
            ledger.start(id);
        }
        let Some(editor) = editor else {
            return Ok(cancelled().into());
        };

        // Once dispatched, finish the save/acknowledgement and receipt
        // together even if the client stops waiting.
        let must_finish = tracking.is_some() || args["backend"] == "session";
        let history = self.requests.clone();
        let call = async move {
            let response = editor
                .call(&name, args, read_only)
                .await
                .unwrap_or_else(failure);
            if let Some(id) = tracking {
                history.lock().await.finish(&id, &response);
            }
            response
        };
        let result = if must_finish {
            tokio::spawn(call)
                .await
                .map_err(|e| ErrorData::internal_error(e.to_string(), None))?
        } else {
            tokio::select! {
                biased;
                _ = ctx.ct.cancelled() => failure(anyhow::anyhow!("request cancelled")),
                r = call => r,
            }
        };
        Ok(result.into())
    }
}
fn main() -> Result<()> {
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .build()?;
    let result = runtime.block_on(run());
    // A blocking stdin read may outlive SIGTERM while a client holds its pipe open.
    runtime.shutdown_timeout(std::time::Duration::from_millis(300));
    result
}
async fn run() -> Result<()> {
    let mut catalog = Catalog::new()?;
    // Put the selection in argv: lazy launchers may cache tools/list by command
    // and arguments but not include the inherited environment in that key.
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let profile = match args.as_slice() {
        [] => "all",
        [flag, value] if flag == "--tools" => {
            value.to_str().context("invalid tool profile encoding")?
        }
        _ => anyhow::bail!("Usage: aseprite-mcp-rs [--tools all|base|drawing,animation,export]"),
    };
    let hidden = catalog.select(profile)?;
    let skills = skills::Skills::new(&hidden)?;
    let editor = Arc::new(Mutex::new(Editor::new().await?));
    let idle = editor.clone();
    let requests = Arc::new(Mutex::new(requests::Ledger::default()));
    let history = requests.clone();
    tokio::spawn(async move {
        loop {
            tokio::time::sleep(Duration::from_secs(10)).await;
            history.lock().await.expire();
            if let Ok(e) = idle.try_lock() {
                e.previews.expire();
                if let Err(err) = e.session.lock().await.idle().await {
                    eprintln!("session idle cleanup: {err:#}");
                }
            }
        }
    });
    let server = Server {
        catalog,
        skills,
        editor: editor.clone(),
        requests: requests.clone(),
    };
    #[cfg(unix)]
    let mut term = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    #[cfg(windows)]
    let mut term = tokio::signal::windows::ctrl_break()?;
    let run = async {
        let svc = server.serve(rmcp::transport::stdio()).await?;
        svc.waiting().await?;
        Ok::<_, anyhow::Error>(())
    };
    let result = tokio::select! {r=run=>r,_=term.recv()=>Ok(()),_=tokio::signal::ctrl_c()=>Ok(())};
    let clean = async { editor.lock().await.session.lock().await.shutdown().await };
    tokio::time::timeout(Duration::from_secs(3), clean)
        .await
        .context("editor shutdown timed out")??;
    result
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn property_numbers_reject_rounded_overflow_before_tracking() -> Result<()> {
        for raw in [
            "-9223372036854775808",
            "9223372036854775807",
            "0.125",
            "-23.5",
        ] {
            Catalog::validate_property(&serde_json::from_str(raw)?)?;
        }
        for raw in [
            "9223372036854775808",
            "18446744073709551617",
            "18446744073709551618",
            "-9223372036854775809",
            "1e24",
            "-1e24",
        ] {
            let value: Value = serde_json::from_str(raw)?;
            assert!(
                Catalog::validate_property(&json!({"nested":[value]})).is_err(),
                "{raw}"
            );
        }
        Ok(())
    }

    #[test]
    fn dialog_deadline_reaches_the_editor() -> Result<()> {
        let catalog = Catalog::new()?;
        for (args, expected) in [
            (json!({}), json!(300)),
            (json!({"timeoutSeconds":1}), json!(1)),
            (json!({"timeoutSeconds":1.5}), json!(1.5)),
            (json!({"timeoutSeconds":3600}), json!(3600)),
        ] {
            let (handler, request) = catalog.resolve("show_dialog", args)?;
            assert_eq!(handler, "ask_user");
            assert_eq!(request["timeoutSeconds"], expected);
        }
        for bad in [json!(null), json!(0), json!(3601), json!("1")] {
            assert!(
                catalog
                    .resolve("show_dialog", json!({"timeoutSeconds":bad}))
                    .is_err()
            );
        }
        Ok(())
    }

    #[test]
    fn public_tool_guidance() -> Result<()> {
        let catalog = Catalog::new()?;
        let described = |field: &Value| {
            field["description"]
                .as_str()
                .is_some_and(|s| !s.trim().is_empty())
        };
        for tool in &catalog.tools {
            let name = &tool.name;
            assert!(
                tool.description
                    .as_deref()
                    .is_some_and(|s| !s.trim().is_empty()),
                "{name}"
            );
            for (key, field) in tool.input_schema["properties"].as_object().unwrap() {
                // Grouped tools describe each operation next to its own arguments.
                if key == "operation"
                    && let Some(arms) = Catalog::variants(tool)
                {
                    assert!(
                        !arms.is_empty() && arms.iter().all(described),
                        "{name}.{key}"
                    );
                } else {
                    assert!(described(field), "{name}.{key} needs a description");
                }
                if let Some(default) = field.get("default") {
                    assert!(jsonschema::is_valid(field, default), "{name}.{key} default");
                }
            }
        }
        Ok(())
    }

    #[test]
    fn text_measurement_is_read_only_unless_another_step_writes() -> Result<()> {
        let catalog = Catalog::new()?;
        let measure = json!({"tool":"draw.text","args":{"text":"X","measureOnly":true}});
        let draw = json!({"tool":"draw.text","args":{"text":"X"}});
        let (_, args) = catalog.resolve(
            "draw",
            json!({"operation":{"kind":"text","text":"X","measureOnly":true}}),
        )?;
        assert!(catalog.read_only("draw", &args));
        for (steps, expected) in [(json!([measure]), true), (json!([measure, draw]), false)] {
            let (_, args) = catalog.resolve("apply_batch", json!({"operations":steps}))?;
            assert_eq!(catalog.read_only("apply_batch", &args), expected);
        }
        Ok(())
    }

    #[test]
    fn feedback_scope() -> Result<()> {
        let c = Catalog::new()?;
        let count = c
            .tools
            .iter()
            .filter(|tool| {
                let schema = &tool.input_schema["properties"]["feedback"];
                if schema.is_null() {
                    return false;
                }
                assert!(schema.get("$ref").is_none());
                assert_eq!(schema["additionalProperties"], false);
                true
            })
            .count();
        assert_eq!(count, 15);
        let op = json!({"kind":"pixels","pixels":[{"x":0,"y":0,"color":"#ffffff"}]});
        for feedback in [
            json!({}),
            json!({"frame":0}),
            json!({"frame":65536}),
            json!({"frame":1,"include":[]}),
            json!({"frame":1,"include":["unknown"]}),
            json!({"frame":1,"include":["stats","stats"]}),
            json!({"frame":1,"maxSize":2049}),
            json!({"frame":1,"out":"owned.png"}),
        ] {
            assert!(
                c.resolve("draw", json!({"operation":op,"feedback":feedback}))
                    .is_err()
            );
        }
        let request = json!({"frame":1,"include":["stats","validate"]});
        let (_, a) = c.resolve("draw", json!({"operation":op,"feedback":request}))?;
        assert_eq!(a["feedback"], request);
        assert!(
            c.resolve(
                "inspect_sprite",
                json!({"operation":{"kind":"info"},"feedback":request})
            )
            .is_err()
        );
        assert!(
            c.resolve(
                "apply_batch",
                json!({"operations":[{"tool":"draw.pixels",
            "args":{"pixels":op["pixels"],"feedback":request}}]})
            )
            .is_err()
        );
        Ok(())
    }

    #[test]
    fn contract() {
        let c = Catalog::new().unwrap();
        assert_eq!(c.tools.len(), 42);
        for args in [
            json!({"pixels":[[1,2,"red"]]}),
            json!({"pixels":[{"x":1,"color":"red"}]}),
            json!({"bogus":true}),
        ] {
            let mut op = args;
            op["kind"] = json!("pixels");
            assert!(c.resolve("draw", json!({"operation":op})).is_err());
        }
        for t in &c.tools {
            let schema = Value::Object((*t.input_schema).clone());
            assert!(!schema.to_string().contains("x-handler"));
            assert!(!schema.to_string().contains("\"items\":["));
            jsonschema::validator_for(&schema).unwrap();
            let hints = t.annotations.as_ref().unwrap();
            assert!(hints.read_only_hint.is_some() && hints.destructive_hint.is_some());
            assert_eq!(
                hints.open_world_hint,
                Some(matches!(
                    t.name.as_ref(),
                    "run_cli" | "run_lua" | "run_command"
                ))
            );
            if let Some(arms) = Catalog::variants(t) {
                let mut kinds = std::collections::HashSet::new();
                for arm in arms {
                    let kind = arm["properties"]["kind"]["enum"][0].as_str().unwrap();
                    assert!(kinds.insert(kind));
                    assert_eq!(arm["additionalProperties"], false);
                    for key in arm["properties"].as_object().unwrap().keys() {
                        assert!(schema["properties"].get(key).is_none(), "{kind}.{key}");
                    }
                }
            }
        }
        for name in ["api_docs", "list_preferences", "list_commands"] {
            let r = reference::lookup(name, &json!({})).unwrap();
            assert!(
                !serde_json::to_value(r).unwrap()["content"][0]["text"]
                    .as_str()
                    .unwrap()
                    .is_empty()
            );
        }
    }

    #[test]
    fn scoped_operations() {
        let c = Catalog::new().unwrap();
        let args = json!({"backend":"batch","sprite":"a.ase","save":false,
            "operation":{"kind":"text","text":"ok"}});
        assert_eq!(
            c.resolve("draw", args).unwrap(),
            (
                "draw_text".into(),
                json!({"backend":"batch","sprite":"a.ase","save":false,"text":"ok"})
            )
        );
        for (tool, handler, args) in [
            (
                "set_preference",
                "preferences",
                json!({"action":"set","section":"general","option":"language","value":"en"}),
            ),
            (
                "write_clipboard",
                "clipboard",
                json!({"action":"set_text","text":"sample"}),
            ),
            ("read_clipboard", "clipboard", json!({"action":"get_image"})),
        ] {
            assert_eq!(
                c.resolve(tool, args.clone()).unwrap(),
                (handler.into(), args)
            );
        }
        for (tool, args) in [
            (
                "edit_colors",
                json!({"operation":{"kind":"filter","filter":"SaveFile"}}),
            ),
            ("draw_pixels", json!({})),
            ("draw", json!({"kind":"pixels"})),
            ("draw", json!({"operation":{"kind":"draw_pixels"}})),
            ("draw", json!({"operation":{"kind":"text"}})),
            (
                "draw",
                json!({"operation":{"kind":"pixels","sprite":"other"}}),
            ),
            (
                "draw",
                json!({"operation":{"kind":"run_lua","code":"return 1"}}),
            ),
            (
                "inspect_sprite",
                json!({"operation":{"kind":"view","zoom":4}}),
            ),
            (
                "inspect_sprite",
                json!({"operation":{"kind":"selection","action":"all"}}),
            ),
            (
                "inspect_metadata",
                json!({"operation":{"kind":"properties","action":"delete"}}),
            ),
            (
                "inspect_tiles",
                json!({"operation":{"kind":"tilemap","action":"set"}}),
            ),
            (
                "inspect_editor",
                json!({"operation":{"kind":"preference","action":"set","section":"general","option":"language"}}),
            ),
            (
                "preview",
                json!({"operation":{"kind":"gif","file":"out.gif"}}),
            ),
            (
                "read_clipboard",
                json!({"action":"get_image","file":"out.png"}),
            ),
            ("read_clipboard", json!({"action":"clear"})),
            (
                "apply_batch",
                json!({"operations":[{"tool":"draw.pixels","args":{"kind":"clear"}}]}),
            ),
            (
                "apply_batch",
                json!({"operations":[{"tool":"draw.pixels","args":{},"handler":"run_lua"}]}),
            ),
            (
                "apply_batch",
                json!({"operations":[{"tool":"draw_pixels","args":{}}]}),
            ),
            (
                "apply_batch",
                json!({"operations":[{"tool":"inspect_metadata.events","args":{"action":"delete"}}]}),
            ),
            (
                "apply_batch",
                json!({"operations":[{"tool":"edit_layers.add","args":{"count":3}}]}),
            ),
        ] {
            assert!(c.resolve(tool, args).is_err(), "{tool}");
        }
        let (_, args) = c
            .resolve(
                "apply_batch",
                json!({"operations":[
                    {"tool":"edit_layers.add","args":{"name":"ink"}},
                    {"tool":"edit_frames.add","args":{"count":2}},
                    {"tool":"inspect_metadata.events","args":{"action":"list"}}
                ]}),
            )
            .unwrap();
        assert_eq!(args["operations"][0]["handler"], "add_layer");
        assert_eq!(args["operations"][1]["handler"], "add_frames");
        assert_eq!(args["operations"][2]["handler"], "animation_events");
        let batch = c.tools.iter().find(|t| t.name == "apply_batch").unwrap();
        for key in
            batch.input_schema["properties"]["operations"]["items"]["properties"]["tool"]["enum"]
                .as_array()
                .unwrap()
        {
            assert!(c.handlers.contains_key(key.as_str().unwrap()), "{key}");
        }
    }
}
