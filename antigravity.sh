#!/usr/bin/bash
set -euo pipefail

APP_DIR="@LIBDIR@/antigravity"
FLAGS_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/antigravity-flags.conf"

EXTRA_FLAGS=()
if [[ -f "$FLAGS_FILE" ]]; then
    while IFS= read -r line; do
        [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
        EXTRA_FLAGS+=("$line")
    done < "$FLAGS_FILE"
fi

# Auto-select Wayland or X11 unless running headless or overridden in antigravity-flags.conf
DEFAULT_FLAGS=()
if [[ "${ELECTRON_OZONE_PLATFORM_HINT:-}" != "headless" ]]; then
    DEFAULT_FLAGS+=(--ozone-platform-hint=auto)
fi

# Upstream renamed the Electron binary to antigravity-app in 2.42.0
for BIN in "$APP_DIR/antigravity-app" "$APP_DIR/antigravity"; do
    [[ -x "$BIN" ]] && break
done

exec "$BIN" "${DEFAULT_FLAGS[@]}" "${EXTRA_FLAGS[@]}" "$@"
