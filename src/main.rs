mod animation;
mod bridge;
mod editor;
mod frames;
mod output;
mod reference;
mod skills;

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use editor::Editor;
use rmcp::{ErrorData, RoleServer, ServerHandler, ServiceExt, model::*, service::RequestContext};
use serde_json::{Value, json};
use std::collections::HashMap;
use tokio::sync::Mutex;

type Reply = CallToolResult;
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
    if ["output", "saved", "warning"]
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
}
impl Catalog {
    fn new() -> Result<Self> {
        let mut tools: Vec<Tool> = serde_json::from_str(include_str!("../tools.json"))?;
        let mut names = std::collections::HashSet::new();
        for t in &mut tools {
            if let Some(hint) = &mut t.annotations {
                hint.idempotent_hint.get_or_insert(false);
            }
            ensure!(names.insert(t.name.clone()), "duplicate tool {}", t.name);
        }
        Ok(Self { tools })
    }
    fn validate(&self, name: &str, args: &Value) -> Result<()> {
        let tool = self
            .tools
            .iter()
            .find(|t| t.name == name)
            .context("unknown tool")?;
        // Compile only the requested schema so idle sessions retain just the catalog.
        let validator = jsonschema::validator_for(&Value::Object((*tool.input_schema).clone()))?;
        validator
            .validate(args)
            .map_err(|e| anyhow::anyhow!("{name}: {} at {}", e, e.instance_path()))?;
        if name == "batch_operations" {
            for (i, op) in args["operations"]
                .as_array()
                .context("missing operations")?
                .iter()
                .enumerate()
            {
                let key = op["tool"].as_str().context("missing tool")?;
                let fields = &op["args"];
                for k in ["sprite", "backend", "save", "fromSprite"] {
                    ensure!(
                        fields.get(k).is_none(),
                        "step {} ({key}): {k} cannot override batch scope",
                        i + 1
                    );
                }
                self.validate(key, fields)
                    .with_context(|| format!("step {} ({key})", i + 1))?;
            }
        }
        Ok(())
    }
}
struct Server {
    catalog: Catalog,
    skills: skills::Skills,
    editor: Mutex<Editor>,
}
impl ServerHandler for Server {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(ServerCapabilities::builder().enable_tools().enable_resources().enable_skills().build())
          .with_server_info(Implementation::new(env!("CARGO_PKG_NAME"),env!("CARGO_PKG_VERSION")))
          .with_instructions("Auto uses an attached editor, otherwise batch. In batch, supply a sprite file. Edits save by default. Use backend=live for unsaved work. Coordinates are {x,y}, pixels are {x,y,color}. Frames and layers start at 1.")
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
        let name = request.name.as_ref();
        self.catalog
            .validate(name, &args)
            .map_err(|e| ErrorData::invalid_params(format!("{e:#}"), None))?;
        // Serialize the entire read/edit/save cycle, including the active canvas.
        let result = tokio::select! {
            biased;
            _=ctx.ct.cancelled()=>Err(anyhow::anyhow!("request cancelled")),
            r=async{self.editor.lock().await.call(name,args).await}=>r
        };
        Ok(result
            .unwrap_or_else(|e| Reply::error(vec![ContentBlock::text(format!("{e:#}"))]))
            .into())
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
    let server = Server {
        catalog: Catalog::new()?,
        skills: skills::Skills::new()?,
        editor: Mutex::new(Editor::new().await?),
    };
    let mut term = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    let run = async {
        let svc = server.serve(rmcp::transport::stdio()).await?;
        svc.waiting().await?;
        Ok::<_, anyhow::Error>(())
    };
    tokio::select! {r=run=>r,_=term.recv()=>Ok(()),_=tokio::signal::ctrl_c()=>Ok(())}
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn contract() {
        let c = Catalog::new().unwrap();
        assert_eq!(c.tools.len(), 89);
        for args in [
            json!({"pixels":[[1,2,"red"]]}),
            json!({"pixels":[{"x":1,"color":"red"}]}),
            json!({"bogus":true}),
        ] {
            assert!(c.validate("draw_pixels", &args).is_err());
        }
        for t in &c.tools {
            let schema = Value::Object((*t.input_schema).clone());
            assert!(!schema.to_string().contains("\"items\":["));
            jsonschema::validator_for(&schema).unwrap();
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
}
