#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command "$PYTHON"
require_command docker
require_command gdown
validate_local_cleanup
validate_image_partitioning

GDRIVE_FILE_ID="${GDRIVE_FILE_ID:-}"
GDRIVE_FILE_NAME="${GDRIVE_FILE_NAME:-$GDRIVE_FILE_ID}"
GDRIVE_IS_FOLDER="${GDRIVE_IS_FOLDER:-false}"
tag="gdrive-$GDRIVE_FILE_ID"
[[ "$GDRIVE_FILE_ID" =~ ^[A-Za-z0-9_-]+$ && ${#tag} -le 128 ]] ||
    fail "Invalid GDRIVE_FILE_ID or Docker tag length."
if [[ "$GDRIVE_FILE_NAME" == . || "$GDRIVE_FILE_NAME" == .. ||
      "$GDRIVE_FILE_NAME" == */* || "$GDRIVE_FILE_NAME" =~ [[:cntrl:]] ]]; then
    fail "GDRIVE_FILE_NAME must be a single filename without control characters."
fi
case "$GDRIVE_IS_FOLDER" in true|false) ;; *) fail "GDRIVE_IS_FOLDER must be true or false." ;; esac
output_image="${GDRIVE_OUTPUT_IMAGE:-${DOCKERHUB_USERNAME:-}/test:$tag}"
[[ -n "${DOCKERHUB_USERNAME:-}" || -n "${GDRIVE_OUTPUT_IMAGE:-}" ]] ||
    fail "DOCKERHUB_USERNAME or GDRIVE_OUTPUT_IMAGE is required."
GDRIVE_WORK_DIR="${GDRIVE_WORK_DIR:-${BUILD_DIR:-$ROOT_DIR/build}/gdrive}"
[[ "$GDRIVE_WORK_DIR" == /* ]] || GDRIVE_WORK_DIR="$ROOT_DIR/$GDRIVE_WORK_DIR"
mkdir -p -- "$GDRIVE_WORK_DIR"
run_dir="$(mktemp -d "$GDRIVE_WORK_DIR/run.XXXXXX")"
completed=false
trap 'if [[ "${CLEANUP_LOCAL_FILES:-false}" == true && "$completed" == true ]]; then rm -rf -- "$run_dir"; fi' EXIT
source_dir="$run_dir/model"
mkdir -p -- "$source_dir"
df -h "$GDRIVE_WORK_DIR" "$ROOT_DIR"
if [[ "$GDRIVE_IS_FOLDER" == true ]]; then
    gdown --folder --output "$source_dir/" "$GDRIVE_FILE_ID"
else
    gdown --output "$source_dir/$GDRIVE_FILE_NAME" "$GDRIVE_FILE_ID"
fi
df -h "$GDRIVE_WORK_DIR" "$ROOT_DIR"
build_layered_image "$source_dir" "$run_dir/context" /data "$output_image" gdrive
completed=true
