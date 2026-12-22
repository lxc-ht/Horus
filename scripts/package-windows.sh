#!/bin/bash
# Baut das Windows-Paket mit eingebautem uv aus dem aktuellen Commit.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "$#" -ne 1 ]; then
    printf 'Aufruf: %s AUSGABEORDNER\n' "$0" >&2
    exit 2
fi
mkdir -p "$1"
archive="$(cd "$1" && pwd)/Horus-Windows-x64.zip"
temp="$(mktemp -d)"
trap 'rm -rf "$temp"' EXIT

uv_version=0.13.7
uv_archive=uv-x86_64-pc-windows-msvc.zip
uv_sha256=0cdc5b38fe5a8168ed6a25814f5ba43c21d313dd3187314fccb37b7cec46e021
curl -fLsS --retry 3 -o "$temp/$uv_archive" "https://github.com/astral-sh/uv/releases/download/$uv_version/$uv_archive"
(cd "$temp" && printf '%s  %s\n' "$uv_sha256" "$uv_archive" | shasum -a 256 -c -) >&2

# Nur versionierte Dateien, nie die lokale Zuordnung oder .env.
git archive --prefix=Horus/ HEAD -- .python-version pyproject.toml uv.lock LICENSE THIRD_PARTY_NOTICES.md \
    README.md README.en.md docs 'Horus starten.bat' src/harness web examples benchmarks | tar -xf - -C "$temp"

mkdir "$temp/Horus/.horus"
unzip -q "$temp/$uv_archive" uv.exe -d "$temp/Horus/.horus"
for license in LICENSE-APACHE LICENSE-MIT; do
    curl -fLsS --retry 3 -o "$temp/Horus/.horus/uv-$license" "https://raw.githubusercontent.com/astral-sh/uv/$uv_version/$license"
done

rm -f "$archive"
(cd "$temp" && zip -qrX "$archive" Horus)
printf '%s\n' "$archive"
