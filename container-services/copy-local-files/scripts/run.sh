#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command "$PYTHON"
require_command docker
validate_local_cleanup
validate_image_partitioning

[[ -n "${SOURCE_DIR:-}" ]] || fail "SOURCE_DIR is required."
[[ "$SOURCE_DIR" == /* ]] || SOURCE_DIR="$ROOT_DIR/$SOURCE_DIR"
[[ -d "$SOURCE_DIR" ]] || fail "SOURCE_DIR must be an existing directory."
[[ -n "${OUTPUT_IMAGE:-}" ]] || fail "OUTPUT_IMAGE is required."
source_dir="$(cd -- "$SOURCE_DIR" && pwd)"
WORK_DIR="${WORK_DIR:-$BUILD_DIR/local}"
[[ "$WORK_DIR" == /* ]] || WORK_DIR="$ROOT_DIR/$WORK_DIR"
mkdir -p -- "$WORK_DIR"
run_dir="$(mktemp -d "$WORK_DIR/run.XXXXXX")"
completed=false
trap 'if [[ "${CLEANUP_LOCAL_FILES:-false}" == true && "$completed" == true ]]; then rm -rf -- "$run_dir"; fi' EXIT
build_layered_image "$source_dir" "$run_dir/context" "${DESTINATION_DIR:-/data}" "$OUTPUT_IMAGE"
completed=true
