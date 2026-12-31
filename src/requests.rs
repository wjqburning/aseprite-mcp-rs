// The ledger belongs to one stdio server. Keep identities even when an image is
// too large to cache: losing a preview must never turn a retry into a new edit.
use super::*;
use std::time::Instant;
const LIMIT: usize = 1024;
const MAX_BYTES: usize = 16 << 20;
const TTL: Duration = Duration::from_secs(600);

#[derive(Default)]
pub struct Ledger(HashMap<String, Entry>);
struct Entry {
    input: Vec<u8>,
    finished: Option<Instant>,
    state: &'static str,
    response: Option<Vec<u8>>,
}
impl Ledger {
    pub fn expire(&mut self) {
        self.0
            .retain(|_, v| v.finished.is_none_or(|t| t.elapsed() < TTL));
    }
    fn bytes(&self) -> usize {
        self.0
            .values()
            .map(|e| e.input.len() + e.response.as_ref().map_or(0, Vec::len))
            .sum()
    }
    pub fn query(&mut self, id: &str) -> Value {
        self.expire();
        match self.0.get(id) {
            Some(e) => json!({"requestId":id,"state":e.state,"replayable":e.response.is_some()}),
            None => json!({"requestId":id,"state":"unknown","replayable":false}),
        }
    }
    pub fn begin(&mut self, id: &str, name: &str, args: &Value) -> Result<Option<Reply>> {
        self.expire();
        let input = serde_json::to_vec(&(name, args))?;
        if let Some(entry) = self.0.get(id) {
            ensure!(
                entry.input == input,
                "requestId already used with different arguments"
            );
            if let Some(raw) = &entry.response {
                return Ok(Some(serde_json::from_slice(raw)?));
            }
            anyhow::bail!(
                "requestId already registered ({}). No replay available. Check get_status and the target before further edits.",
                entry.state
            )
        }
        ensure!(
            self.0.len() < LIMIT && self.bytes() + input.len() <= MAX_BYTES,
            "request history full. Edit not started."
        );
        self.0.insert(
            id.into(),
            Entry {
                input,
                finished: None,
                state: "queued",
                response: None,
            },
        );
        Ok(None)
    }
    pub fn start(&mut self, id: &str) {
        let entry = self.0.get_mut(id).expect("queued requests never expire");
        debug_assert_eq!(entry.state, "queued");
        entry.state = "running";
    }
    pub fn cancel(&mut self, id: &str) {
        let entry = self.0.get_mut(id).expect("queued requests never expire");
        debug_assert_eq!(entry.state, "queued");
        entry.state = "cancelled";
        entry.finished = Some(Instant::now());
    }
    pub fn finish(&mut self, id: &str, response: &Reply) {
        let room = (MAX_BYTES - self.bytes()).min(256 << 10);
        let entry = self.0.get_mut(id).expect("active requests never expire");
        // An error (especially a transport timeout) is not proof of rollback.
        entry.state = if response.is_error == Some(true) {
            "unknown"
        } else {
            "completed"
        };
        entry.finished = Some(Instant::now());
        let mut bytes = vec![0u8; room];
        let mut sink = bytes.as_mut_slice();
        if serde_json::to_writer(&mut sink, response).is_ok() {
            let n = room - sink.len();
            bytes.truncate(n);
            bytes.shrink_to_fit();
            entry.response = Some(bytes);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn replay_and_expiry() -> Result<()> {
        let mut ledger = Ledger::default();
        let args = json!({"frame":1});
        assert!(ledger.begin("a", "draw", &args)?.is_none());
        assert!(ledger.begin("a", "draw", &args).is_err());
        assert!(ledger.begin("a", "other", &args).is_err());
        assert_eq!(ledger.query("a")["state"], "queued");
        ledger.start("a");
        assert_eq!(ledger.query("a")["state"], "running");
        ledger.finish("a", &text(json!("saved")));
        assert!(ledger.begin("a", "draw", &args)?.is_some());
        ledger.0.get_mut("a").unwrap().finished = Some(Instant::now() - TTL);
        assert_eq!(ledger.query("a")["state"], "unknown");
        assert!(ledger.begin("b", "draw", &args)?.is_none());
        ledger.start("b");
        ledger.finish("b", &text(json!("x".repeat(300000))));
        ledger.begin("c", "draw", &args)?;
        ledger.cancel("c");
        assert_eq!(ledger.query("c")["state"], "cancelled");
        assert!(ledger.begin("c", "draw", &args).is_err());
        assert!(ledger.begin("b", "draw", &args).is_err());
        assert_eq!(ledger.query("b")["state"], "completed");
        Ok(())
    }
}
