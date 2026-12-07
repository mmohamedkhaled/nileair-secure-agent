#!/usr/bin/env bash
# Install a CI scanner binary at a pinned version, verified by SHA-256 (C-20; M1 SC-21:
# "pinned version and checksum"). Owner: Rinal. Linux x86-64 runners only.
#
#   infra/ci/install-tool.sh gitleaks|trivy|osv-scanner [dest_dir]
#
# Checksums were copied from each release's published checksum file on 7 Dec 2026. Versions
# follow the same 7-day cooldown as packages (Trivy 0.77.0 was 6 days old: 0.76.2 is used).
# To bump: change version, URL and SHA-256 together in a reviewed PR.
set -euo pipefail
tool="${1:?tool name}"; dest="${2:-$HOME/.local/bin}"
case "$tool" in
  gitleaks)
    url="https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz"
    sha="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb" ;;
  trivy)
    url="https://github.com/aquasecurity/trivy/releases/download/v0.76.2/trivy_0.76.2_Linux-64bit.tar.gz"
    sha="bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf" ;;
  osv-scanner)
    url="https://github.com/google/osv-scanner/releases/download/v2.7.1/osv-scanner_linux_amd64"
    sha="fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8" ;;
  *) echo "unknown tool: $tool" >&2; exit 2 ;;
esac
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -sSfL --retry 3 -o "$tmp/download" "$url"
echo "$sha  $tmp/download" | sha256sum -c --quiet - \
  || { echo "::error::checksum mismatch for $tool: refusing to install"; exit 1; }
mkdir -p "$dest"
if [[ "$url" == *.tar.gz ]]; then
  tar -xzf "$tmp/download" -C "$tmp" "$tool"
  install -m 0755 "$tmp/$tool" "$dest/$tool"
else
  install -m 0755 "$tmp/download" "$dest/$tool"
fi
echo "installed $tool (sha256 verified) to $dest"
