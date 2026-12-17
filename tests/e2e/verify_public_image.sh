#!/usr/bin/env bash
# For maintainers after making the package public. Never sends local registry credentials.
set -euo pipefail
image="${1:?usage: bash tests/e2e/verify_public_image.sh ghcr.io/OWNER/devflow:vX.Y.Z}"
[[ "$image" =~ ^ghcr\.io/[a-z0-9_-]+/[a-z0-9_.-]+:v[0-9]+\.[0-9]+\.[0-9]+$ ]] || {
  echo 'Use an exact GHCR semantic version tag, not :demo or :latest.' >&2
  exit 2
}
config="$(mktemp -d)"
trap 'rm -f "$config/config.json"; rmdir "$config"' EXIT
printf '{}\n' > "$config/config.json"
export DOCKER_CONFIG="$config"
docker manifest inspect "$image" | python3 -c '
import json, sys
data = json.load(sys.stdin)
platforms = {(m["platform"].get("os"), m["platform"].get("architecture")) for m in data.get("manifests", [])}
assert {("linux", "amd64"), ("linux", "arm64")} <= platforms, platforms
print("Anonymous manifest has linux/amd64 and linux/arm64.")
'
for platform in linux/amd64 linux/arm64; do
  docker pull --platform "$platform" "$image"
done
printf 'Anonymous exact-version pulls passed: %s\n' "$image"
