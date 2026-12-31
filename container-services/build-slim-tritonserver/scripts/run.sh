#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="${ROOT_DIR:-$(cd -- "$SCRIPT_DIR/../../.." && pwd)}"
ROOT_DIR="$(cd -- "$ROOT_DIR" && pwd)" || { echo "Error: ROOT_DIR does not exist." >&2; exit 1; }
TRITON_TAG="${TRITON_TAG-24.05}"
PYTHON="${PYTHON:-python3}"
DOCKERHUB_USERNAME="${DOCKERHUB_USERNAME-lokeshkurre}"
BACKENDS="${BACKENDS-python dali onnxruntime tensorrt}"
REPOAGENTS="${REPOAGENTS-}"
ENABLE_GPU="${ENABLE_GPU-ON}"
BUILD_DIR="${BUILD_DIR:-build}"
DOCKERFILE_DIR="${DOCKERFILE_DIR:-$BUILD_DIR/docker}"
TRITON_SRC="${TRITON_SRC:-container-services/build-slim-tritonserver/extern/tritonserver}"
TRITON_FULL_IMAGE="${TRITON_FULL_IMAGE-nvcr.io/nvidia/tritonserver:${TRITON_TAG}-py3}"
TRITON_MIN_IMAGE="${TRITON_MIN_IMAGE-nvcr.io/nvidia/tritonserver:${TRITON_TAG}-py3-min}"
OUTPUT_IMAGE="${OUTPUT_IMAGE-${DOCKERHUB_USERNAME}/tritonserver:${TRITON_TAG}-py3-slim}"
WRAPPER_IMAGE="${WRAPPER_IMAGE-${DOCKERHUB_USERNAME}/tritonserver:${TRITON_TAG}-py3-slim-fastapi}"
SKIP_PULL="${SKIP_PULL-false}"
VERBOSE="${VERBOSE-false}"
TMPDIR="${TMPDIR:-$BUILD_DIR/tmp}"
[[ "$TMPDIR" == /* ]] || TMPDIR="$ROOT_DIR/$TMPDIR"
PYTHONPYCACHEPREFIX="${PYTHONPYCACHEPREFIX:-$TMPDIR/pycache}"
export TMPDIR PYTHONPYCACHEPREFIX

[[ "$TRITON_SRC" = /* ]] || TRITON_SRC="$ROOT_DIR/$TRITON_SRC"
[[ "$DOCKERFILE_DIR" = /* ]] || DOCKERFILE_DIR="$ROOT_DIR/$DOCKERFILE_DIR"
DOCKERFILE_PATH="$DOCKERFILE_DIR/Dockerfile.compose"
WRAPPER_DOCKERFILE="$SCRIPT_DIR/../Dockerfile"

fail() { echo "Error: $*" >&2; exit 1; }
require_command() { command -v "$1" >/dev/null 2>&1 || fail "Required command not found: $1"; }
validate() {
    case "$ENABLE_GPU" in ON|OFF) ;; *) fail "ENABLE_GPU must be ON or OFF." ;; esac
    case "$SKIP_PULL" in true|false) ;; *) fail "SKIP_PULL must be true or false." ;; esac
    case "$VERBOSE" in true|false) ;; *) fail "VERBOSE must be true or false." ;; esac
    [[ -n "$TRITON_TAG" && -n "$TRITON_FULL_IMAGE" && -n "$TRITON_MIN_IMAGE" &&
       -n "$OUTPUT_IMAGE" && -n "$WRAPPER_IMAGE" ]] || fail "Image names and TRITON_TAG must not be empty."
}
info() {
    printf 'Triton tag: %s\nBackends: %s\nRepo agents: %s\nGPU: %s\nFull image: %s\nMinimal source image: %s\nOutput image: %s\nWrapper image: %s\nDockerfile directory: %s\n' \
        "$TRITON_TAG" "$BACKENDS" "${REPOAGENTS:-none}" "$ENABLE_GPU" \
        "$TRITON_FULL_IMAGE" "$TRITON_MIN_IMAGE" "$OUTPUT_IMAGE" "$WRAPPER_IMAGE" "$DOCKERFILE_DIR"
}
compose() {
    require_command "$PYTHON"
    require_command docker
    [[ -f "$TRITON_SRC/compose.py" ]] || fail "Missing $TRITON_SRC/compose.py; initialize the Triton submodule first."
    mkdir -p -- "$DOCKERFILE_DIR"
    local -a flags=(--image "full,$TRITON_FULL_IMAGE" --image "min,$TRITON_MIN_IMAGE"
        --dry-run --container-version "$TRITON_TAG" --work-dir "$DOCKERFILE_DIR")
    local -a backends agents
    local item
    read -r -a backends <<< "$BACKENDS"
    read -r -a agents <<< "$REPOAGENTS"
    for item in "${backends[@]}"; do flags+=(--backend "$item"); done
    for item in "${agents[@]}"; do flags+=(--repoagent "$item"); done
    if [[ "$ENABLE_GPU" == ON ]]; then flags+=(--enable-gpu); else flags+=(--enable-gpu false); fi
    [[ "$SKIP_PULL" == true ]] && flags+=(--skip-pull)
    [[ "$VERBOSE" == true ]] && flags+=(--verbose)
    (cd -- "$TRITON_SRC" && "$PYTHON" compose.py "${flags[@]}")
    [[ -f "$DOCKERFILE_PATH" ]] || fail "compose.py did not generate $DOCKERFILE_PATH."
    printf 'Generated %s\n' "$DOCKERFILE_PATH"
}
build() {
    require_command docker
    compose
    docker build -t "$OUTPUT_IMAGE" -f "$DOCKERFILE_PATH" "$TRITON_SRC"
}
build_wrapper() {
    require_command docker
    [[ -f "$WRAPPER_DOCKERFILE" ]] || fail "Missing wrapper Dockerfile: $WRAPPER_DOCKERFILE"
    docker build --build-arg "BASE_IMAGE=$OUTPUT_IMAGE" -t "$WRAPPER_IMAGE" -f "$WRAPPER_DOCKERFILE" "$ROOT_DIR"
}
update_submodule() {
    require_command git
    require_command realpath
    [[ -f "$ROOT_DIR/.gitmodules" ]] || fail "Missing $ROOT_DIR/.gitmodules."
    local requested_path submodule_path key path registered_paths
    requested_path="$(realpath -m -- "$TRITON_SRC")"
    submodule_path=""
    registered_paths="$(git config --file "$ROOT_DIR/.gitmodules" --get-regexp '^submodule\..*\.path$')" ||
        fail "Could not read registered submodule paths from .gitmodules."
    while read -r key path; do
        if [[ "$(realpath -m -- "$ROOT_DIR/$path")" == "$requested_path" ]]; then
            submodule_path="$path"
            break
        fi
    done <<< "$registered_paths"
    [[ -n "$submodule_path" ]] || fail "TRITON_SRC is not a registered submodule: $TRITON_SRC"
    git check-ref-format --branch "r$TRITON_TAG" >/dev/null || fail "Invalid Triton release branch: r$TRITON_TAG"
    git -C "$ROOT_DIR" submodule update --init -- "$submodule_path"
    git -C "$TRITON_SRC" fetch origin "r$TRITON_TAG"
    git -C "$TRITON_SRC" checkout --detach FETCH_HEAD
}
login() {
    if [[ -n "${SOURCE_ACCESS_TOKEN:-}" ]]; then
        printf '%s' "$SOURCE_ACCESS_TOKEN" | docker login nvcr.io --username '$oauthtoken' --password-stdin
    fi
    if [[ -n "${DOCKERHUB_TOKEN:-}" ]]; then
        [[ -n "$DOCKERHUB_USERNAME" ]] || fail "DOCKERHUB_USERNAME is required for Docker Hub login."
        printf '%s' "$DOCKERHUB_TOKEN" | docker login --username "$DOCKERHUB_USERNAME" --password-stdin
    fi
}

operation="${1-help}"
[[ $# -le 1 ]] || fail "Expected one operation."
case "$operation" in help|info) ;; *) mkdir -p -- "$TMPDIR" ;; esac
case "$operation" in
    help)
        cat <<'EOF'
Usage: make -C container-services/build-slim-tritonserver [target] [VARIABLE=value ...]
Root entry point: make push-triton2hub TRITON_ACTION=<target>
Targets: help info compose build push-minimal build-fastapi-wrapper
         push-fastapi-wrapper build-and-push update-submodule
Configuration: TRITON_TAG PYTHON DOCKERHUB_USERNAME BACKENDS REPOAGENTS ENABLE_GPU
  BUILD_DIR DOCKERFILE_DIR TRITON_SRC TRITON_FULL_IMAGE TRITON_MIN_IMAGE
  OUTPUT_IMAGE WRAPPER_IMAGE SKIP_PULL VERBOSE
Optional login: SOURCE_ACCESS_TOKEN (NGC), DOCKERHUB_TOKEN (Docker Hub)
EOF
        ;;
    info) validate; info ;;
    compose) validate; compose ;;
    build) validate; build ;;
    push-minimal) validate; build; docker push "$OUTPUT_IMAGE" ;;
    build-fastapi-wrapper) validate; build_wrapper ;;
    push-fastapi-wrapper) validate; build_wrapper; docker push "$WRAPPER_IMAGE" ;;
    update-submodule) validate; update_submodule ;;
    build-and-push)
        validate
        require_command git
        require_command "$PYTHON"
        require_command docker
        update_submodule
        login
        build
        docker push "$OUTPUT_IMAGE"
        build_wrapper
        docker push "$WRAPPER_IMAGE"
        ;;
    *) fail "Unknown operation: $operation" ;;
esac
