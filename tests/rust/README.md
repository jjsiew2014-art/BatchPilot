# Rust Core Tests

Rust unit and integration tests live inside the Cargo crate so `cargo test` discovers and executes them automatically:

- Unit tests:
  - `core/rust/src/state_machine/mod.rs`
  - `core/rust/src/file_scanner/mod.rs`
  - `core/rust/src/hashing/mod.rs`
- Integration tests:
  - `core/rust/tests/core_integration.rs`

Run from `core/rust/`:
```bash
cargo test
```
