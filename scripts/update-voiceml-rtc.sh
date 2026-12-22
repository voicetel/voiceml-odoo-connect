#!/usr/bin/env bash
# Verify or vendor the published RTC SDK bundles.
#
# The integrity value and the tarball both come from the npm registry metadata,
# so this check catches a truncated or replaced download but is NOT an
# independent supply-chain signature: whoever controls the registry response
# controls both sides. Treat a matching result as consistency with npm, review
# the upstream release notes and the diff before committing an update, and see
# scripts/README.md for the trust boundary.
set -euo pipefail

mode=${1:---check}
provider=${2:-voiceml}
if [[ $# -gt 2 || ( $mode != --check && $mode != --update && $mode != --verify ) ]]; then
    echo "Usage: bash scripts/update-voiceml-rtc.sh [--check|--update|--verify] [voiceml|twilio]" >&2
    exit 2
fi

root="$(dirname "$0")/.."
case "$provider" in
    voiceml)
        package=@voicetel.com/voiceml-rtc
        bundle_dir="$root/voiceml_connector/static/lib/voiceml-rtc"
        bundle_path=dist/browser/voiceml-rtc.min.js
        license=LICENSE
        ;;
    twilio)
        package=@twilio/voice-sdk
        bundle_dir="$root/voiceml_twilio_phone/static/lib/twilio-voice"
        bundle_path=dist/twilio.min.js
        license=LICENSE.md
        ;;
    *)
        echo "Unknown SDK provider: $provider" >&2
        exit 2
        ;;
esac

registry=https://registry.npmjs.org/
bundle=${bundle_path##*/}

if [[ $mode == --verify ]]; then
    version=$(cat "$bundle_dir/VERSION")
else
    version=$(npm view --prefer-online --registry "$registry" "$package@latest" version)
fi
if [[ ! $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "Expected a stable RTC SDK version, got: $version" >&2
    exit 1
fi
if [[ $mode == --check && $version != "$(cat "$bundle_dir/VERSION")" ]]; then
    echo "npm latest is $package@$version; the bundled SDK is out of date." >&2
    echo "Run: bash scripts/update-voiceml-rtc.sh --update $provider" >&2
    exit 1
fi

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

expected=$(npm view --registry "$registry" "$package@$version" dist.integrity)
archive_name=$(npm pack --registry "$registry" --pack-destination "$scratch" \
    --ignore-scripts --silent "$package@$version")
archive="$scratch/${archive_name##*/}"
actual="sha512-$(openssl dgst -sha512 -binary "$archive" | openssl base64 -A)"
if [[ $actual != "$expected" ]]; then
    echo "RTC SDK tarball integrity check failed for $version." >&2
    exit 1
fi

tar -xOf "$archive" "package/$bundle_path" >"$scratch/$bundle"
tar -xOf "$archive" "package/$license" >"$scratch/$license"
printf '%s\n' "$version" >"$scratch/VERSION"

for file in "$bundle" "$license" VERSION; do
    if [[ $mode == --update ]]; then
        cp -- "$scratch/$file" "$bundle_dir/$file"
    elif ! cmp -s "$scratch/$file" "$bundle_dir/$file"; then
        echo "$package $file does not match npm ($version)." >&2
        if [[ $mode == --check ]]; then
            echo "Run: bash scripts/update-voiceml-rtc.sh --update $provider" >&2
        fi
        exit 1
    fi
done
echo "Bundled $package matches npm ($version)."
