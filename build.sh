#!/usr/bin/bash
# Build the SRPM and an installable RPM for this machine's arch (x86_64 or aarch64).
#
# Usage:
#   ./build.sh                               # fetch the latest tarballs from upstream
#   ./build.sh X64_TARBALL ARM64_TARBALL     # each a local path or an https:// URL
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOPDIR="$SCRIPT_DIR/rpmbuild"

srpm=$("$SCRIPT_DIR/make-srpm.sh" "$TOPDIR/SRPMS" "$@" | tail -1)

echo "==> Building RPM from $srpm in $TOPDIR ..."
rpmbuild --define "_topdir $TOPDIR" --define "_tmppath /tmp" --rebuild "$srpm"

echo ""
echo "==> Build complete:"
ls -lh "$srpm" "$TOPDIR"/RPMS/"$(uname -m)"/*.rpm
