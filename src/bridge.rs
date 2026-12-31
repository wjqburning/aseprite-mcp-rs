use super::*;
use futures_util::{SinkExt, StreamExt};
use std::{
    io::Write,
    path::{Path, PathBuf},
};
use tokio::{
    net::{TcpListener, TcpStream},
    sync::{mpsc, oneshot, watch},
    time::{self, Duration, timeout},
};
use tokio_tungstenite::{
    WebSocketStream, accept_hdr_async_with_config,
    tungstenite::{
        Message,
        handshake::server::{ErrorResponse, Request, Response},
        protocol::WebSocketConfig,
    },
};

type Socket = WebSocketStream<TcpStream>;
struct Call {
    body: String,
    answer: oneshot::Sender<Result<Value>>,
}
#[derive(Clone)]
struct State {
    status: Value,
    tx: Option<mpsc::Sender<Call>>,
}
pub struct Bridge {
    state: watch::Receiver<State>,
}

impl Bridge {
    pub async fn new(port: u16, extension: PathBuf) -> Self {
        let listener = if port == 0 {
            None
        } else {
            Some(TcpListener::bind(("127.0.0.1", port)).await)
        };
        Self::from_listener(port, extension, listener)
    }

    fn from_listener(
        port: u16,
        extension: PathBuf,
        listener: Option<std::io::Result<TcpListener>>,
    ) -> Self {
        let (tx, state) = watch::channel(State {
            status: json!({"port":port,"listening":false,"connected":false}),
            tx: None,
        });
        if let Some(first) = listener {
            if first.is_ok() {
                tx.send_modify(|s| s.status["listening"] = json!(true));
            }
            tokio::spawn(async move {
                let mut bound = first;
                loop {
                    match bound {
                        Ok(listener) => {
                            tx.send_replace(idle(port));
                            loop {
                                tokio::select! {
                                    _=tx.closed()=>return,
                                    incoming=listener.accept()=>match incoming{
                                        Ok((socket,_))=>{
                                            let result=connection(socket,port,&tx,&extension).await;
                                            let prev=tx.send_replace(idle(port));
                                            if let Err(e)=result && prev.tx.is_some(){eprintln!("live bridge: {e:#}");}
                                        }
                                        Err(e)=>{eprintln!("bridge accept: {e}");break;}
                                    }
                                }
                            }
                        }
                        Err(e) => {
                            tx.send_replace(State{status:json!({"port":port,"listening":false,"connected":false,"error":e.to_string()}),tx:None});
                        }
                    }
                    tokio::select! {_=tx.closed()=>return,_=time::sleep(Duration::from_secs(15))=>{}}
                    bound = TcpListener::bind(("127.0.0.1", port)).await;
                }
            });
        }
        Self { state }
    }
    pub fn connected(&self) -> bool {
        self.state.borrow().tx.is_some()
    }
    pub fn status(&self) -> Value {
        self.state.borrow().status.clone()
    }
    pub async fn call(&self, body: String, limit: Duration) -> Result<Value> {
        let tx = self
            .state
            .borrow()
            .tx
            .clone()
            .context("live editor not connected; check status and the Aseprite MCP Bridge")?;
        let (answer, rx) = oneshot::channel();
        timeout(limit, async {
            tx.send(Call { body, answer })
                .await
                .map_err(|_| anyhow::anyhow!("editor disconnected"))?;
            rx.await
                .context("editor disconnected; check the canvas before retrying")?
        })
        .await
        .context("editor timed out; check canvas before retrying")?
    }
}
fn idle(port: u16) -> State {
    State {
        status: json!({"port":port,"connected":false,"listening":true}),
        tx: None,
    }
}

async fn send(ws: &mut Socket, s: String) -> Result<()> {
    timeout(Duration::from_secs(5), ws.send(Message::Text(s.into()))).await??;
    Ok(())
}
async fn read(ws: &mut Socket) -> Result<String> {
    loop {
        match ws.next().await.context("connection lost")?? {
            Message::Text(s) => return Ok(s.to_string()),
            Message::Ping(_) => ws.flush().await?,
            Message::Pong(_) => {}
            _ => anyhow::bail!("live connection closed or invalid message"),
        }
    }
}
#[cfg(unix)]
fn check_directory(extension: &Path) -> Result<()> {
    use std::os::unix::fs::MetadataExt;
    let dir = extension.symlink_metadata()?;
    // SAFETY: geteuid reads the calling process identity and takes no pointers.
    let uid = unsafe { libc::geteuid() };
    ensure!(
        dir.is_dir() && dir.mode() & 0o022 == 0 && dir.uid() == uid,
        "unsafe bridge directory"
    );
    Ok(())
}
#[cfg(windows)]
use crate::windows::check_directory;

// Each peer proves access to the same private extension directory. Never send
// runtime code or document requests until both one-use proofs are checked.
async fn authenticate(ws: &mut Socket, extension: &Path) -> Result<()> {
    check_directory(extension)?;
    let mut ticket = tempfile::Builder::new()
        .prefix(".mcp-auth-")
        .rand_bytes(20)
        .tempfile_in(extension)?;
    let name = ticket
        .path()
        .file_name()
        .and_then(|s| s.to_str())
        .context("missing ticket name")?
        .to_owned();
    let proof = || -> Result<String> {
        let mut bytes = [0; 32];
        getrandom::fill(&mut bytes)?;
        Ok(STANDARD.encode(bytes))
    };
    let server = proof()?;
    let client = proof()?;
    writeln!(ticket, "{server}\n{client}")?;
    send(ws, format!("AUTH\n{name}\n{server}")).await?;
    ensure!(
        read(ws).await? == format!("PROOF\n{client}"),
        "bridge authentication failed"
    );
    ticket.close()?;
    Ok(())
}
async fn handshake(stream: TcpStream, extension: &Path) -> Result<(Socket, Value)> {
    let host = stream.local_addr()?.to_string();
    let check = move |req: &Request, response: Response| {
        let h = req.headers();
        let valid = req.uri().path() == "/"
            && h.get_all("host").iter().count() == 1
            && h.get("host")
                .is_some_and(|v| v.as_bytes() == host.as_bytes())
            && h.get_all("origin").iter().count() <= 1
            && h.get("origin")
                .is_none_or(|v| v.as_bytes() == format!("ws://{host}").as_bytes());
        if valid {
            Ok(response)
        } else {
            let mut error = ErrorResponse::new(Some("local extension required".into()));
            *error.status_mut() = tokio_tungstenite::tungstenite::http::StatusCode::FORBIDDEN;
            Err(error)
        }
    };
    let cfg = WebSocketConfig::default()
        .max_message_size(Some(32 << 20))
        .max_frame_size(Some(32 << 20));
    let mut ws = accept_hdr_async_with_config(stream, check, Some(cfg)).await?;
    ensure!(
        read(&mut ws).await? == "HELLO 2",
        "expected authenticated bridge v2"
    );
    authenticate(&mut ws, extension).await?;
    send(
        &mut ws,
        format!(
            "RUNTIME\n{}",
            editor::RUNTIME.replace("@LIVE_EPOCH@", &session::random_id()?)
        ),
    )
    .await?;
    let msg = read(&mut ws).await?;
    let mut r = decode(
        msg.strip_prefix("READY\n")
            .context("expected READY")?
            .as_bytes(),
    )?;
    ensure!(!r["result"].is_null(), "empty READY");
    Ok((ws, r["result"].take()))
}

// A fresh queue belongs to each connection. Never replay an outstanding edit
// after disconnect, timeout or cancellation.
async fn connection(
    stream: TcpStream,
    port: u16,
    state: &watch::Sender<State>,
    extension: &Path,
) -> Result<()> {
    let (mut ws, info) = timeout(Duration::from_secs(10), handshake(stream, extension)).await??;
    let (tx, mut rx) = mpsc::channel::<Call>(1);
    state.send_replace(State {
        status: json!({"port":port,"connected":true,"listening":true,"aseprite":info}),
        tx: Some(tx),
    });
    let generation = session::random_id()?;
    let mut seq = 0u64;
    let mut ping = time::interval(Duration::from_secs(5));
    ping.tick().await;
    loop {
        let Some(mut call) = (tokio::select! {
            _=state.closed()=>return Ok(()),
            _=ping.tick()=>{send(&mut ws,"PING".into()).await?;continue},
            v=read(&mut ws)=>{v?;anyhow::bail!("unsolicited editor message")},
            call=rx.recv()=>call,
        }) else {
            return Ok(());
        };
        if call.answer.is_closed() {
            continue;
        }
        seq += 1;
        send(&mut ws, format!("CALL {seq}\n{}", call.body)).await?;
        let msg = loop {
            tokio::select! {
                _=call.answer.closed()=>return Ok(()),
                _=ping.tick()=>send(&mut ws,"PING".into()).await?,
                v=read(&mut ws)=>break v?,
            }
        };
        let raw = msg
            .strip_prefix(&format!("RESULT {seq}\n"))
            .context("unexpected response from editor")?;
        let reply = decode(raw.as_bytes()).map(|mut response| {
            // Sprite IDs are local to one running editor.
            if let Some(id) = response.get_mut("previewDocument") {
                *id = json!([generation, *id]);
            }
            response
        });
        let _ = call.answer.send(reply);
    }
}

#[tokio::test]
async fn live_protocol() -> Result<()> {
    use tokio_tungstenite::{
        connect_async,
        tungstenite::{Error, client::IntoClientRequest},
    };
    // Keep the ephemeral port reserved even while other tests spawn processes.
    let listener = TcpListener::bind(("127.0.0.1", 0)).await?;
    let port = listener.local_addr()?.port();
    let root = tempfile::tempdir()?;
    #[cfg(windows)]
    windows::make_private(root.path())?;
    let b = Bridge::from_listener(port, root.path().to_owned(), Some(Ok(listener)));
    assert_eq!(b.status()["listening"], true);
    let url = format!("ws://127.0.0.1:{port}");
    let request = |origin: &str| -> Result<_> {
        let mut req = url.as_str().into_client_request()?;
        req.headers_mut().insert("origin", origin.parse()?);
        Ok(req)
    };
    timeout(Duration::from_secs(5),async{
        for origin in [&url.replace("ws:","http:"),"https://example.org","ws://127.0.0.1:1"]{
            assert!(matches!(connect_async(request(origin)?).await,Err(Error::Http(r)) if r.status()==403));
        }
        for greeting in ["HELLO\n1.3","HELLO 2"] {
            let (mut ws,_) = connect_async(request(&url)?).await?;
            ws.send(Message::text(greeting)).await?;
            if greeting == "HELLO 2" {
                assert!(ws.next().await.unwrap()?.to_text()?.starts_with("AUTH\n"));
                ws.send(Message::text("PROOF\nwrong")).await?;
            }
            assert!(!matches!(ws.next().await, Some(Ok(Message::Text(_)))));
            assert!(!b.connected());
        }
        let (mut ws,_) = connect_async(request(&url)?).await?;
        ws.send(Message::text("HELLO 2")).await?;
        let auth=ws.next().await.unwrap()?.into_text()?;
        let (name,server)=auth.strip_prefix("AUTH\n").unwrap().split_once('\n').unwrap();
        let path=root.path().join(name);
        let contents=std::fs::read_to_string(&path)?;
        let (first,second)=contents.trim_end().split_once('\n').unwrap();
        assert_eq!(server,first);
        ws.send(Message::text(format!("PROOF\n{second}"))).await?;
        assert!(ws.next().await.unwrap()?.to_text()?.starts_with("RUNTIME\n"));
        assert!(!path.exists());
        ws.send(Message::text("READY\n{\"ok\":true,\"result\":{\"mode\":\"live\"}}")).await?;
        while !b.connected(){tokio::task::yield_now().await;}
        let call=b.call(json!({"tool":"app_state","args":{}}).to_string(),Duration::from_secs(3));
        let editor=async{
            assert!(ws.next().await.unwrap()?.to_text()?.starts_with("CALL 1\n"));
            ws.send(Message::text("RESULT 1\n{\"ok\":true,\"result\":{}}")).await?;
            Ok::<_,anyhow::Error>(())
        };
        let (result,())=tokio::try_join!(call,editor)?;
        assert_eq!(result["result"],json!({}));
        Ok::<_,anyhow::Error>(())
    }).await?
}
