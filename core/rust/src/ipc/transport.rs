use crate::events::AppEvent;
use crate::ipc::protocol::{IpcRequest, IpcResponse};
use crate::ipc::router::handle_request;
use crate::services::AppContext;
use serde_json::json;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::sync::mpsc;

/// Runs the JSON Lines IPC server loop over stdin/stdout.
/// - Requests are processed concurrently on Tokio tasks so long operations (imports/hashing)
///   never block lightweight requests or event streaming.
/// - Outbound lines (responses and async events) are serialized through one dedicated writer task
///   so JSON lines are never interleaved.
pub async fn run_stdio_server(ctx: AppContext) -> anyhow::Result<()> {
    let (out_tx, mut out_rx) = mpsc::unbounded_channel::<String>();

    // Dedicated stdout writer task
    let writer_handle = tokio::spawn(async move {
        let mut stdout = tokio::io::stdout();
        while let Some(line) = out_rx.recv().await {
            if let Err(e) = stdout.write_all(line.as_bytes()).await {
                tracing::error!(error = %e, "Failed writing IPC line to stdout");
                break;
            }
            if let Err(e) = stdout.write_all(b"\n").await {
                tracing::error!(error = %e, "Failed writing newline to stdout");
                break;
            }
            if let Err(e) = stdout.flush().await {
                tracing::error!(error = %e, "Failed flushing stdout");
                break;
            }
        }
    });

    // Forward async domain events to stdout
    let mut event_rx = ctx.events.subscribe();
    let event_tx = out_tx.clone();
    let event_handle = tokio::spawn(async move {
        loop {
            match event_rx.recv().await {
                Ok(evt) => {
                    if let Ok(serialized) = serde_json::to_string(&evt) {
                        if event_tx.send(serialized).is_err() {
                            break;
                        }
                    }
                }
                Err(tokio::sync::broadcast::error::RecvError::Lagged(skipped)) => {
                    tracing::warn!(skipped, "IPC event stream lagged; continuing event forwarding");
                    continue;
                }
                Err(tokio::sync::broadcast::error::RecvError::Closed) => break,
            }
        }
    });

    // Emit CORE_READY event immediately once ready to accept commands
    let ready = AppEvent::new(
        "CORE_READY",
        json!({
            "core_version": env!("CARGO_PKG_VERSION"),
            "database_path": ctx.paths.database_file.to_string_lossy()
        }),
    );
    if let Ok(line) = serde_json::to_string(&ready) {
        let _ = out_tx.send(line);
    }

    // Read JSON Lines from stdin
    let stdin = tokio::io::stdin();
    let mut lines = BufReader::new(stdin).lines();

    while let Some(line) = lines.next_line().await? {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }

        match serde_json::from_str::<IpcRequest>(trimmed) {
            Ok(req) => {
                let ctx_clone = ctx.clone();
                let tx_clone = out_tx.clone();
                tokio::spawn(async move {
                    let resp = handle_request(&ctx_clone, req).await;
                    if let Ok(serialized) = serde_json::to_string(&resp) {
                        let _ = tx_clone.send(serialized);
                    }
                });
            }
            Err(parse_err) => {
                tracing::warn!(error = %parse_err, "Received malformed IPC JSON line");
                // Try best-effort extraction of `id` so caller can correlate the error
                let fallback_id = serde_json::from_str::<serde_json::Value>(trimmed)
                    .ok()
                    .and_then(|v| v.get("id").and_then(|i| i.as_str()).map(ToString::to_string))
                    .unwrap_or_else(|| "unknown".to_string());
                let resp = IpcResponse::error(
                    fallback_id,
                    "INVALID_JSON",
                    format!("Malformed IPC JSON request: {parse_err}"),
                    None,
                );
                if let Ok(serialized) = serde_json::to_string(&resp) {
                    let _ = out_tx.send(serialized);
                }
            }
        }
    }

    tracing::info!("IPC stdin closed; shutting down Rust Core cleanly");
    drop(out_tx);
    event_handle.abort();
    let _ = writer_handle.await;
    Ok(())
}
