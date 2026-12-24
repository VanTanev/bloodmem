#!/bin/sh
set -eu

archive="blood-$BLOOD_VERSION-$1.tar.gz"
sha256=$2
cd "$RUNNER_TEMP"
curl -fsSL --retry 3 "https://github.com/anomalyco/blood/releases/download/v$BLOOD_VERSION/$archive" -o "$archive"
printf '%s  %s\n' "$sha256" "$archive" | shasum -a 256 -c -
mkdir blood
tar -xzf "$archive" -C blood
test -x blood/blood
test -s blood/std-store/sysroot.k2
echo "$RUNNER_TEMP/blood" >> "$GITHUB_PATH"
echo "BLOOD_STD_STORE=$RUNNER_TEMP/blood/std-store" >> "$GITHUB_ENV"
