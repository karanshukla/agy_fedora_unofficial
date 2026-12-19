#!/bin/bash
# Build a source RPM of Antigravity from either the upstream release or local tarballs.
# The SRPM carries both the x64 and the arm64 tarball; the spec unpacks the one for the build arch.
#
# Usage:
#   ./make-srpm.sh OUTDIR                          # fetch the latest tarballs from upstream
#   ./make-srpm.sh OUTDIR X64_TARBALL ARM64_TARBALL # each a local path or an https:// URL

set -euo pipefail

OUT=$(realpath -m "${1:?Usage: $0 OUTDIR [X64_TARBALL ARM64_TARBALL]}")
X64_SRC="${2:-}"
ARM_SRC="${3:-}"
HERE=$(cd "$(dirname "$0")" && pwd)
REL=$(tr -d '[:space:]' < "$HERE/RELEASE")

[[ $REL =~ ^[0-9]+$ ]] || { echo "bad RELEASE: '$REL'" >&2; exit 1; }
if [[ -n "$X64_SRC" && -z "$ARM_SRC" ]]; then
    echo "give both the x64 and the arm64 tarball, or neither" >&2
    exit 1
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

EXPECTED_VER=""
mkdir -p "$WORK/in"

if [[ -z "$X64_SRC" ]]; then
    IFS=$'\t' read -r EXPECTED_VER X64_SRC ARM_SRC < <("$HERE/latest-version.sh" --url)
    echo "Upstream Antigravity $EXPECTED_VER: $X64_SRC $ARM_SRC" >&2
fi

fetch() { # SRC DEST
    if [[ "$1" =~ ^https:// ]]; then
        curl -fsSL "$1" -o "$2"
    else
        [[ -f "$1" ]] || { echo "tarball not found: $1" >&2; exit 1; }
        cp -f "$1" "$2"
    fi
}

# Print the version in TARBALL's TOPDIR/resources/app.asar -> package.json.
asar_version() { # TARBALL TOPDIR
    tar -xzf "$1" -C "$WORK" "$2/resources/app.asar"
    python3 -I - "$WORK/$2/resources/app.asar" <<'EOF'
import json, struct, sys

with open(sys.argv[1], "rb") as f:
    _, header_size, _, str_len = struct.unpack("<IIII", f.read(16))
    header = json.loads(f.read(str_len).decode("utf-8"))
    info = header["files"]["package.json"]
    f.seek(8 + header_size + int(info["offset"]))
    pkg = json.loads(f.read(info["size"]).decode("utf-8"))
    print(pkg["version"])
EOF
}

fetch "$X64_SRC" "$WORK/in/Antigravity-x64.tar.gz"
fetch "$ARM_SRC" "$WORK/in/Antigravity-arm64.tar.gz"

VER=$(asar_version "$WORK/in/Antigravity-x64.tar.gz" Antigravity-x64)
ARM_VER=$(asar_version "$WORK/in/Antigravity-arm64.tar.gz" Antigravity-arm64)
[[ $VER =~ ^[0-9][0-9.]*$ ]] || { echo "unexpected app.asar version: '$VER'" >&2; exit 1; }
if [[ "$ARM_VER" != "$VER" ]]; then
    echo "::error::x64 app.asar version ($VER) != arm64 app.asar version ($ARM_VER)" >&2
    exit 2
fi
if [[ -n "$EXPECTED_VER" && "$VER" != "$EXPECTED_VER" ]]; then
    echo "::error::manifest version ($EXPECTED_VER) != app.asar version ($VER)" >&2
    exit 2
fi

cp -f "$HERE/antigravity.desktop" "$HERE/antigravity.sh" "$HERE/antigravity.spec" "$HERE/patch-asar.py" "$WORK/in/"

python3 -I - "$WORK/in/antigravity.spec" "$VER" "$REL" <<'EOF'
import re, sys

path, ver, rel = sys.argv[1:4]
s = open(path).read()
s, n1 = re.subn(r'^(Version:\s*)\S+', r'\g<1>' + ver, s, count=1, flags=re.M)
s, n2 = re.subn(r'^(Release:\s*)\S+', r'\g<1>' + rel + '%{?dist}', s, count=1, flags=re.M)
if n1 != 1 or n2 != 1:
    sys.exit("failed to update Version/Release in antigravity.spec")
open(path, "w").write(s)
EOF

mkdir -p "$OUT"
rpmbuild -bs "$WORK/in/antigravity.spec" \
    --define "_topdir $WORK/rpmbuild" \
    --define "_tmppath /tmp" \
    --define "_sourcedir $WORK/in" \
    --define "_srcrpmdir $OUT" >&2

shopt -s nullglob
srpms=("$OUT"/antigravity-"$VER"-"$REL".*.src.rpm)
[[ ${#srpms[@]} -eq 1 ]] || { echo "expected 1 SRPM in $OUT, got ${#srpms[@]}" >&2; exit 1; }
echo "${srpms[0]}"
