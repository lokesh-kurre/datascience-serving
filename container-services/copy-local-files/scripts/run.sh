#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command "$PYTHON"
require_command docker
validate_local_cleanup
validate_image_partitioning

[[ -n "${LOCAL_SOURCE_DIR:-}" ]] || fail "LOCAL_SOURCE_DIR is required."
[[ "$LOCAL_SOURCE_DIR" == /* ]] || LOCAL_SOURCE_DIR="$ROOT_DIR/$LOCAL_SOURCE_DIR"
[[ -d "$LOCAL_SOURCE_DIR" ]] || fail "LOCAL_SOURCE_DIR must be an existing directory."
[[ -n "${LOCAL_OUTPUT_IMAGE:-}" ]] || fail "LOCAL_OUTPUT_IMAGE is required."
source_dir="$(cd -- "$LOCAL_SOURCE_DIR" && pwd)"
LOCAL_WORK_DIR="${LOCAL_WORK_DIR:-$BUILD_DIR/local}"
[[ "$LOCAL_WORK_DIR" == /* ]] || LOCAL_WORK_DIR="$ROOT_DIR/$LOCAL_WORK_DIR"
prepare_layered_workspace "$source_dir" "$LOCAL_WORK_DIR"
build_layered_image "$source_dir" "$LOCAL_WORK_DIR/context" "${LOCAL_DESTINATION_DIR:-/data}" "$LOCAL_OUTPUT_IMAGE"
