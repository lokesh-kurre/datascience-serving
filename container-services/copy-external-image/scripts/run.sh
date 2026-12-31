#!/usr/bin/env bash
set -euo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)/scripts/container-common.sh"
require_command docker
require_command skopeo

SOURCE_IMAGE="${SOURCE_IMAGE:-}"
SOURCE_USERNAME="${SOURCE_USERNAME:-}"
SOURCE_ACCESS_TOKEN="${SOURCE_ACCESS_TOKEN:-}"
REGISTRY_PATTERN='[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]+)?'
PATH_COMPONENT='[a-z0-9]+(([._]|__|-+)[a-z0-9]+)*'
VERSION_PATTERN='[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}'
if [[ ! "$SOURCE_IMAGE" =~ ^$REGISTRY_PATTERN/($PATH_COMPONENT/)*$PATH_COMPONENT(:$VERSION_PATTERN)?$ ]]; then
    fail "SOURCE_IMAGE must be registry/path/image[:version]; digests and URLs are not supported."
fi
registry="${SOURCE_IMAGE%%/*}"
last_component="${SOURCE_IMAGE##*/}"
image_name="${last_component%%:*}"
if [[ "$last_component" == *:* ]]; then
    version="${last_component##*:}"
else
    version=latest
    SOURCE_IMAGE="$SOURCE_IMAGE:latest"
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
if [[ "$registry" == nvcr.io && -z "$SOURCE_USERNAME" && -n "$SOURCE_ACCESS_TOKEN" ]]; then
    SOURCE_USERNAME='$oauthtoken'
fi
if [[ -n "$SOURCE_USERNAME" || -n "$SOURCE_ACCESS_TOKEN" ]]; then
    [[ -n "$SOURCE_USERNAME" && -n "$SOURCE_ACCESS_TOKEN" ]] ||
        fail "Source authentication requires SOURCE_USERNAME and SOURCE_ACCESS_TOKEN."
    printf '%s' "$SOURCE_ACCESS_TOKEN" |
        docker login "$registry" --username "$SOURCE_USERNAME" --password-stdin
fi
copy_flags=(--all)
authfile="${DOCKER_CONFIG:-$HOME/.docker}/config.json"
if [[ -e "$authfile" ]]; then
    [[ -r "$authfile" ]] || fail "Docker authentication file is not readable: $authfile"
    copy_flags+=(--authfile "$authfile")
fi
skopeo copy "${copy_flags[@]}" "docker://$SOURCE_IMAGE" "docker://$output_image"
printf 'Source: %s\nDestination: %s\n' "$SOURCE_IMAGE" "$output_image"
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    printf '### External Image Copied\n- Source: `%s`\n- Destination: `%s`\n' \
        "$SOURCE_IMAGE" "$output_image" >> "$GITHUB_STEP_SUMMARY"
fi
