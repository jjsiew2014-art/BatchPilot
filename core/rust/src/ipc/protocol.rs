use crate::events::PROTOCOL_VERSION;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Debug, Clone, Deserialize)]
pub struct IpcRequest {
    pub id: String,
    #[serde(default = "default_version")]
    pub version: String,
    #[serde(rename = "type")]
    pub command: String,
    #[serde(default = "default_payload")]
    pub payload: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IpcError {
    pub code: String,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IpcResponse {
    pub kind: String,
    pub id: String,
    pub version: String,
    pub status: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<IpcError>,
}

impl IpcResponse {
    pub fn success(id: impl Into<String>, result: Value) -> Self {
        Self {
            kind: "response".to_string(),
            id: id.into(),
            version: PROTOCOL_VERSION.to_string(),
            status: "success".to_string(),
            result: Some(result),
            error: None,
        }
    }

    pub fn error(
        id: impl Into<String>,
        code: impl Into<String>,
        message: impl Into<String>,
        details: Option<Value>,
    ) -> Self {
        Self {
            kind: "response".to_string(),
            id: id.into(),
            version: PROTOCOL_VERSION.to_string(),
            status: "error".to_string(),
            result: None,
            error: Some(IpcError {
                code: code.into(),
                message: message.into(),
                details,
            }),
        }
    }
}

fn default_version() -> String {
    PROTOCOL_VERSION.to_string()
}

fn default_payload() -> Value {
    json!({})
}
