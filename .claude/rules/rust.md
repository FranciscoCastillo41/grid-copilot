---
paths:
  - "**/*.rs"
  - "**/Cargo.toml"
---
# Rust

- Edition 2024, toolchain pinned in `rust-toolchain.toml`. `cargo clippy --all-targets -- -D warnings` with `clippy::pedantic` at warn; allow individual lints only with a comment saying why.
- `#![forbid(unsafe_code)]` in every crate unless an ADR justifies it; each `unsafe` block gets a `// SAFETY:` comment.
- Errors: `thiserror` enums in libraries, `anyhow` with `.context("...")` only in binaries. No `unwrap()`/`expect()` outside tests and provably infallible cases (`expect` message says why).
- Logging with `tracing` (structured fields, spans per batch/file). No `println!` outside CLIs' user output.
- Prefer borrowing and iterators over cloning; measure before optimising and keep the benchmark that proves it.
- Public items have doc comments; every module that parses data has property tests (`proptest`). Tests run with `cargo nextest`.
- Supply chain: `cargo deny check` (licenses, advisories, duplicate versions) must pass.
