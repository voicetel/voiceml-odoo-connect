#!/usr/bin/env bash
set -euo pipefail

mode=${1:---check}
if [[ $# -gt 1 || ( $mode != --check && $mode != --update ) ]]; then
    echo "Usage: bash scripts/update-voiceml-rtc.sh [--check|--update]" >&2
    exit 2
fi

package=@voicetel.com/voiceml-rtc
registry=https://registry.npmjs.org/
bundle_dir="$(dirname "$0")/../voiceml_connector/static/lib/voiceml-rtc"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

version=$(npm view --prefer-online --registry "$registry" "$package@latest" version)
if [[ ! $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "Expected a stable RTC SDK version from npm, got: $version" >&2
    exit 1
fi
expected=$(npm view --registry "$registry" "$package@$version" dist.integrity)
npm pack --registry "$registry" --pack-destination "$scratch" \
    --ignore-scripts --silent "$package@$version" >/dev/null
archive="$scratch/voicetel.com-voiceml-rtc-$version.tgz"
actual="sha512-$(openssl dgst -sha512 -binary "$archive" | openssl base64 -A)"
if [[ $actual != "$expected" ]]; then
    echo "RTC SDK tarball integrity check failed for $version." >&2
    exit 1
fi

tar -xOf "$archive" package/dist/browser/voiceml-rtc.min.js >"$scratch/voiceml-rtc.min.js"
tar -xOf "$archive" package/LICENSE >"$scratch/LICENSE"
printf '%s\n' "$version" >"$scratch/VERSION"

for file in voiceml-rtc.min.js LICENSE VERSION; do
    if [[ $mode == --update ]]; then
        cp -- "$scratch/$file" "$bundle_dir/$file"
    elif ! cmp -s "$scratch/$file" "$bundle_dir/$file"; then
        echo "RTC SDK $file does not match npm latest ($version)." >&2
        echo "Run: bash scripts/update-voiceml-rtc.sh --update" >&2
        exit 1
    fi
done
echo "Bundled VoiceML RTC SDK matches npm latest ($version)."
