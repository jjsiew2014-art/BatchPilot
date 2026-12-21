use std::path::PathBuf;
use tracing_subscriber::EnvFilter;
use ytbs_core::config::AppPaths;
use ytbs_core::database::Database;
use ytbs_core::events::EventBus;
use ytbs_core::ipc::transport::run_stdio_server;
use ytbs_core::services::AppContext;

fn parse_data_dir_arg() -> Option<PathBuf> {
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--data-dir" {
            return args.next().map(PathBuf::from);
        }
        if let Some(val) = arg.strip_prefix("--data-dir=") {
            return Some(PathBuf::from(val));
        }
    }
    None
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    // Log exclusively to stderr so stdout remains clean JSON Lines IPC.
    let filter = EnvFilter::try_from_default_env()
        .unwrap_or_else(|_| EnvFilter::new("ytbs_core=info,sqlx=warn"));
    tracing_subscriber::fmt()
        .with_env_filter(filter)
        .with_writer(std::io::stderr)
        .with_target(true)
        .init();

    let override_dir = parse_data_dir_arg();
    let paths = AppPaths::resolve(override_dir)?;
    paths.ensure_directories()?;

    tracing::info!(
        root = %paths.root_dir.display(),
        db = %paths.database_file.display(),
        "Starting BatchPilot Rust Core Engine"
    );

    let db = Database::connect_and_migrate(&paths).await?;
    let events = EventBus::new(256);
    let ctx = AppContext::new(db, paths, events);

    // Phase 3: spawn local background scheduler (checks due publications every 15s).
    let _scheduler_handle =
        ytbs_core::scheduler::local_service::spawn_background_scheduler(ctx.clone(), 15);

    let res = run_stdio_server(ctx.clone()).await;
    ctx.db.checkpoint_and_close().await;
    res
}
