#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command docker
require_command skopeo

EXTERNAL_SOURCE_IMAGE="${EXTERNAL_SOURCE_IMAGE:-}"
EXTERNAL_SOURCE_USERNAME="${EXTERNAL_SOURCE_USERNAME:-}"
SOURCE_ACCESS_TOKEN="${SOURCE_ACCESS_TOKEN:-}"
REGISTRY_PATTERN='[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]+)?'
PATH_COMPONENT='[a-z0-9]+(([._]|__|-+)[a-z0-9]+)*'
VERSION_PATTERN='[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}'
if [[ ! "$EXTERNAL_SOURCE_IMAGE" =~ ^$REGISTRY_PATTERN/($PATH_COMPONENT/)*$PATH_COMPONENT(:$VERSION_PATTERN)?$ ]]; then
    fail "EXTERNAL_SOURCE_IMAGE must be registry/path/image[:version]; digests and URLs are not supported."
fi
registry="${EXTERNAL_SOURCE_IMAGE%%/*}"
last_component="${EXTERNAL_SOURCE_IMAGE##*/}"
image_name="${last_component%%:*}"
if [[ "$last_component" == *:* ]]; then
    version="${last_component##*:}"
else
    version=latest
    EXTERNAL_SOURCE_IMAGE="$EXTERNAL_SOURCE_IMAGE:latest"
fi
tag="$image_name-$version"
[[ ${#tag} -le 128 ]] || fail "Generated Docker tag exceeds 128 characters."
if [[ -n "${EXTERNAL_OUTPUT_IMAGE:-}" ]]; then
    output_image="$EXTERNAL_OUTPUT_IMAGE"
else
    [[ -n "${DOCKERHUB_USERNAME:-}" ]] || fail "DOCKERHUB_USERNAME is required."
    output_image="$DOCKERHUB_USERNAME/external:$tag"
fi
login_dockerhub
if [[ "$registry" == nvcr.io && -z "$EXTERNAL_SOURCE_USERNAME" && -n "$SOURCE_ACCESS_TOKEN" ]]; then
    EXTERNAL_SOURCE_USERNAME='$oauthtoken'
fi
if [[ -n "$EXTERNAL_SOURCE_USERNAME" || -n "$SOURCE_ACCESS_TOKEN" ]]; then
    [[ -n "$EXTERNAL_SOURCE_USERNAME" && -n "$SOURCE_ACCESS_TOKEN" ]] ||
        fail "Source authentication requires EXTERNAL_SOURCE_USERNAME and SOURCE_ACCESS_TOKEN."
    printf '%s' "$SOURCE_ACCESS_TOKEN" |
        docker login "$registry" --username "$EXTERNAL_SOURCE_USERNAME" --password-stdin
fi
copy_flags=(--all)
authfile="${DOCKER_CONFIG:-$HOME/.docker}/config.json"
if [[ -e "$authfile" ]]; then
    [[ -r "$authfile" ]] || fail "Docker authentication file is not readable: $authfile"
    copy_flags+=(--authfile "$authfile")
fi
skopeo copy "${copy_flags[@]}" "docker://$EXTERNAL_SOURCE_IMAGE" "docker://$output_image"
printf 'Source: %s\nDestination: %s\n' "$EXTERNAL_SOURCE_IMAGE" "$output_image"
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf '### External Image Copied\n- Source: `%s`\n- Destination: `%s`\n' \
        "$EXTERNAL_SOURCE_IMAGE" "$output_image" >> "$GITHUB_STEP_SUMMARY"
fi
