#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST_PATH="$ROOT_DIR/rust/minow_rust_datapipeline/Cargo.toml"

if [[ ! -f "$MANIFEST_PATH" ]]; then
  echo "Cargo manifest not found: $MANIFEST_PATH" >&2
  exit 1
fi

cargo build --release --manifest-path "$MANIFEST_PATH"

case "$(uname -s)" in
  Darwin) LIB_NAME="libminow_rust_datapipeline.dylib" ;;
  Linux) LIB_NAME="libminow_rust_datapipeline.so" ;;
  MINGW*|MSYS*|CYGWIN*) LIB_NAME="minow_rust_datapipeline.dll" ;;
  *)
    echo "Unsupported platform: $(uname -s)" >&2
    exit 1
    ;;
esac

LIB_PATH="$ROOT_DIR/rust/minow_rust_datapipeline/target/release/$LIB_NAME"
if [[ ! -f "$LIB_PATH" ]]; then
  echo "Built library not found: $LIB_PATH" >&2
  exit 1
fi

echo "Rust datapipeline built: $LIB_PATH"
