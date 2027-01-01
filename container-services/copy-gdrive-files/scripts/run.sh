#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command "$PYTHON"
validate_local_cleanup
validate_image_partitioning

operation="${1:-run}"
[[ $# -le 1 ]] || fail "Expected at most one operation."
case "$operation" in run|build|pull-local) ;; *) fail "Unknown operation: $operation" ;; esac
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
source_dir="${GDRIVE_LOCAL_DIR:-$BUILD_DIR/gdrive/$GDRIVE_FILE_ID}"
[[ "$source_dir" == /* ]] || source_dir="$ROOT_DIR/$source_dir"
if [[ "$operation" == pull-local ]]; then
    require_command gdown
    mkdir -p -- "$source_dir"
    report_disk_space "Checking free disk space before the Google Drive download" "$source_dir" "$ROOT_DIR"
    if [[ "$GDRIVE_IS_FOLDER" == true ]]; then
        run_step "Downloading the Google Drive folder into the persistent local directory" \
            gdown --folder --output "$source_dir/" "$GDRIVE_FILE_ID"
    else
        run_step "Downloading the Google Drive file into the persistent local directory" \
            gdown --output "$source_dir/$GDRIVE_FILE_NAME" "$GDRIVE_FILE_ID"
    fi
    report_disk_space "Checking free disk space after the Google Drive download" "$source_dir" "$ROOT_DIR"
    printf 'Downloaded %s to %s\n' "$GDRIVE_FILE_ID" "$source_dir"
    exit 0
fi
[[ -d "$source_dir" ]] ||
    fail "GDRIVE_LOCAL_DIR does not exist. Run make pull-gdrive2local first."
if [[ "$operation" == build ]]; then PUSH=false; fi
require_command docker
output_image="${GDRIVE_OUTPUT_IMAGE:-${DOCKERHUB_USERNAME:-}/test:$tag}"
[[ -n "${DOCKERHUB_USERNAME:-}" || -n "${GDRIVE_OUTPUT_IMAGE:-}" ]] ||
    fail "DOCKERHUB_USERNAME or GDRIVE_OUTPUT_IMAGE is required."
GDRIVE_WORK_DIR="${GDRIVE_WORK_DIR:-${BUILD_DIR:-$ROOT_DIR/build}/gdrive}"
[[ "$GDRIVE_WORK_DIR" == /* ]] || GDRIVE_WORK_DIR="$ROOT_DIR/$GDRIVE_WORK_DIR"
workspace_dir="$GDRIVE_WORK_DIR/.build"
prepare_layered_workspace "$source_dir" "$workspace_dir"
# Arguments: source files, manifest workspace, image destination, and image tag.
build_layered_image "$source_dir" "$workspace_dir" /data "$output_image"
