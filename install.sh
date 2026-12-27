#!/bin/sh
# BloodMem installer. Run it again to update: it only replaces the binary, and
# `memo init` never touches memories that already exist.
#
#   curl -fsSL https://raw.githubusercontent.com/VanTanev/bloodmem/main/install.sh | sh
#
# Set BLOODMEM_VERSION=vX.Y.Z to install a specific release instead of latest.
# Prebuilt Linux x86_64 binaries require x86-64-v3 CPUs.

set -eu

DIR="$HOME/.bloodmem"
REPO="VanTanev/bloodmem"

os="$(uname -s)"
arch="$(uname -m)"

case "$os:$arch" in
  Linux:x86_64|Linux:amd64)
    if ! awk '
      /^flags[[:space:]]*:/ {
        split("", flags)
        for (i = 1; i <= NF; i++) flags[$i] = 1
        supported = (flags["avx2"] && flags["bmi1"] && flags["bmi2"] &&
                     flags["fma"] && flags["f16c"] && flags["movbe"] &&
                     flags["popcnt"] && flags["sse4_2"] &&
                     (flags["xsave"] || flags["osxsave"]) &&
                     (flags["abm"] || flags["lzcnt"]))
        if (!supported) exit
      }
      END { exit !supported }
    ' /proc/cpuinfo; then
      echo "Prebuilt Linux x86_64 binaries require x86-64-v3. AVX2 alone is insufficient." >&2
      echo "Cross-compile with BLOOD_CPU=x86-64 on an x86-64-v3 host: https://github.com/$REPO" >&2
      exit 1
    fi
    archive="bloodmem-linux-x86_64.tar.gz"
    ;;
  Linux:aarch64|Linux:arm64)
    archive="bloodmem-linux-arm64.tar.gz"
    ;;
  Darwin:arm64|Darwin:aarch64)
    macos_ver="$(sw_vers -productVersion 2>/dev/null || true)"
    macos_major="$(printf '%s' "$macos_ver" | cut -d. -f1)"
    case "$macos_major" in
      ''|*[!0-9]*) ;;
      *)
        if [ "$macos_major" -lt 15 ]; then
          echo "Prebuilt macOS arm64 binaries require macOS 15 (Sequoia) or newer (found $macos_ver)." >&2
          exit 1
        fi
        ;;
    esac
    archive="bloodmem-macos-arm64.tar.gz"
    ;;
  Darwin:x86_64)
    echo "Prebuilt macOS binaries support Apple Silicon (arm64) only." >&2
    echo "Intel macOS (x86_64-apple-darwin) is not currently supported by the Blood toolchain." >&2
    exit 1
    ;;
  *)
    echo "Unsupported platform: $os/$arch." >&2
    echo "Build from source with Blood 0.0.23: https://github.com/$REPO" >&2
    exit 1
    ;;
esac

if [ -n "${BLOODMEM_VERSION:-}" ]; then
  base="https://github.com/$REPO/releases/download/$BLOODMEM_VERSION"
else
  base="https://github.com/$REPO/releases/latest/download"
fi

tmp="$(mktemp -d)"
cleanup() {
  rm -rf "$tmp"
}
trap cleanup EXIT

curl -fsSL "$base/$archive" -o "$tmp/$archive"
curl -fsSL "$base/SHA256SUMS.txt" -o "$tmp/SHA256SUMS.txt"

(
  cd "$tmp"
  grep "  $archive\$" SHA256SUMS.txt > archive.sha256 || {
    echo "SHA256SUMS.txt does not list $archive." >&2
    exit 1
  }
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c archive.sha256 >/dev/null
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 -c archive.sha256 >/dev/null
  else
    echo "Neither sha256sum nor shasum is installed; cannot verify download." >&2
    exit 1
  fi
)

tar -xzf "$tmp/$archive" -C "$tmp"
if [ -f "$tmp/memo" ]; then
  bin="$tmp/memo"
elif [ -f "$tmp/bmem" ]; then
  bin="$tmp/bmem"
else
  echo "Archive $archive did not contain memo." >&2
  exit 1
fi

mkdir -p "$DIR"
cp "$bin" "$DIR/memo.new"
chmod +x "$DIR/memo.new"
mv "$DIR/memo.new" "$DIR/memo"

# Clean up before exec because exec replaces the shell and skips EXIT traps.
cleanup
trap - EXIT

exec "$DIR/memo" init
