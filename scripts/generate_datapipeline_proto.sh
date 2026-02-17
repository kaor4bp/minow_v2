#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROTO_ROOT="$ROOT_DIR/proto"
OUT_ROOT="$ROOT_DIR/src/minow/core/datapipeline/proto"

mkdir -p "$OUT_ROOT"
protoc \
  --proto_path="$PROTO_ROOT" \
  --python_out="$OUT_ROOT" \
  "$PROTO_ROOT/datapipeline/v1/datapipeline.proto"

mkdir -p "$OUT_ROOT/datapipeline" "$OUT_ROOT/datapipeline/v1"
cat > "$OUT_ROOT/datapipeline/__init__.py" <<'PY'
# Generated protobuf namespace package for datapipeline contracts.
PY
cat > "$OUT_ROOT/datapipeline/v1/__init__.py" <<'PY'
from minow.core.datapipeline.proto.datapipeline.v1.datapipeline_pb2 import *  # noqa: F401,F403
PY

echo "Generated Python protobuf bindings in $OUT_ROOT"
