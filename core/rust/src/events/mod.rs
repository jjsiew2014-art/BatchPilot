use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use tokio::sync::broadcast;

pub const PROTOCOL_VERSION: &str = "1.0";

/// Structured asynchronous event emitted by Rust Core to connected UI/worker clients.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AppEvent {
    pub kind: String,
    pub version: String,
    pub event: String,
    pub timestamp: String,
    pub payload: Value,
}

impl AppEvent {
    pub fn new(event: impl Into<String>, payload: Value) -> Self {
        Self {
            kind: "event".to_string(),
            version: PROTOCOL_VERSION.to_string(),
            event: event.into(),
            timestamp: Utc::now().to_rfc3339(),
            payload,
        }
    }
}

/// Event bus backed by `tokio::sync::broadcast` so multiple listeners (IPC stdout, tests, monitors)
/// can receive real-time state change notifications without blocking core operations.
#[derive(Clone)]
pub struct EventBus {
    sender: broadcast::Sender<AppEvent>,
}

impl EventBus {
    pub fn new(capacity: usize) -> Self {
        let (sender, _) = broadcast::channel(capacity);
        Self { sender }
    }

    pub fn emit(&self, event_name: impl Into<String>, payload: Value) {
        let evt = AppEvent::new(event_name, payload);
        let _ = self.sender.send(evt);
    }

    pub fn subscribe(&self) -> broadcast::Receiver<AppEvent> {
        self.sender.subscribe()
    }
}
