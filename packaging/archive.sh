#!/bin/sh
set -eu

mkdir -p dist/third-party
cp "$RUNNER_TEMP/blood/LICENSE" "$RUNNER_TEMP/blood/THIRD-PARTY-NOTICES.md" \
   "$RUNNER_TEMP/blood/UNICODE-LICENSE.txt" packaging/NOTICES.txt dist/third-party/
tar -czf "dist/bloodmem-$1.tar.gz" -C dist bmem third-party
