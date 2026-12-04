#!/usr/bin/env python3
"""Patch Linux/Fedora desktop bugs inside upstream Antigravity's resources/app.asar.

Patches applied during RPM %build:
  1. dist/ipcHandlers.js — notification:open-system-preferences:
     Upstream loops over desktop settings commands calling async child_process.exec()
     and returning immediately on the first iteration ('gnome-control-center notifications'),
     so non-GNOME desktops (KDE Plasma, XFCE, COSMIC, etc.) never open settings.
     Replace with a PATH-verified, XDG_CURRENT_DESKTOP-aware detached spawn().
  2. dist/ipcHandlers.js — mic:open-system-preferences:
     Upstream only handles darwin and win32. Add a Linux handler opening the desktop
     environment's sound/audio settings (KDE kcm_pulseaudio, GNOME sound, pavucontrol, etc.).
  3. dist/updater.js — non-AppImage Linux (RPM) auto-updater:
     Upstream's electron-updater uses AppImageUpdater, which logs
     "APPIMAGE env is not defined" on every launch/hour and silently no-ops when the user
     clicks Check for Updates. Skip background polling on non-AppImage Linux installs and
     show a package-manager guidance dialog on manual update checks.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
from typing import Any

BLOCK_SIZE = 4 * 1024 * 1024

LINUX_SETTINGS_HELPER = """
function __agyOpenLinuxSettings(kind) {
    const cp = require('child_process');
    const fsMod = require('fs');
    const pathMod = require('path');
    const pathDirs = (process.env.PATH || '/usr/local/bin:/usr/bin:/bin')
        .split(pathMod.delimiter)
        .filter(Boolean);
    const findBin = (bin) => {
        for (const dir of pathDirs) {
            const full = pathMod.join(dir, bin);
            try {
                if (fsMod.statSync(full).isFile()) {
                    fsMod.accessSync(full, fsMod.constants.X_OK);
                    return full;
                }
            }
            catch {
                // Not executable or missing; try next PATH directory
            }
        }
        return null;
    };
    const desktop = `${process.env.XDG_CURRENT_DESKTOP || ''} ${process.env.DESKTOP_SESSION || ''}`.toLowerCase();
    const byKind = kind === 'microphone'
        ? {
            kde: [
                ['systemsettings', ['kcm_pulseaudio']],
                ['kcmshell6', ['kcm_pulseaudio']],
                ['systemsettings5', ['kcm_pulseaudio']],
                ['kcmshell5', ['kcm_pulseaudio']],
                ['systemsettings', []],
            ],
            gnome: [
                ['gnome-control-center', ['sound']],
                ['gnome-control-center', []],
            ],
            xfce: [
                ['pavucontrol', []],
                ['xfce4-mixer', []],
            ],
            cinnamon: [
                ['cinnamon-settings', ['sound']],
                ['cinnamon-settings', []],
            ],
            mate: [['mate-volume-control', []]],
            cosmic: [
                ['cosmic-settings', ['sound']],
                ['cosmic-settings', []],
            ],
            fallback: [
                ['pavucontrol', []],
                ['pavucontrol-qt', []],
                ['systemsettings', ['kcm_pulseaudio']],
                ['kcmshell6', ['kcm_pulseaudio']],
                ['gnome-control-center', ['sound']],
                ['systemsettings', []],
                ['gnome-control-center', []],
            ],
        }
        : {
            kde: [
                ['systemsettings', ['kcm_notifications']],
                ['kcmshell6', ['kcm_notifications']],
                ['systemsettings5', ['kcm_notifications']],
                ['kcmshell5', ['kcm_notifications']],
                ['systemsettings', []],
            ],
            gnome: [
                ['gnome-control-center', ['notifications']],
                ['gnome-control-center', []],
            ],
            xfce: [['xfce4-notifyd-config', []]],
            cinnamon: [
                ['cinnamon-settings', ['notifications']],
                ['cinnamon-settings', []],
            ],
            mate: [['mate-notification-properties', []]],
            cosmic: [
                ['cosmic-settings', ['notifications']],
                ['cosmic-settings', []],
            ],
            fallback: [
                ['systemsettings', ['kcm_notifications']],
                ['kcmshell6', ['kcm_notifications']],
                ['gnome-control-center', ['notifications']],
                ['xfce4-notifyd-config', []],
                ['systemsettings', []],
                ['gnome-control-center', []],
            ],
        };
    const ordered = [];
    if (desktop.includes('kde') || desktop.includes('plasma')) {
        ordered.push(...byKind.kde);
    }
    else if (desktop.includes('gnome') || desktop.includes('ubuntu') || desktop.includes('pantheon')) {
        ordered.push(...byKind.gnome);
    }
    else if (desktop.includes('xfce')) {
        ordered.push(...byKind.xfce);
    }
    else if (desktop.includes('cinnamon')) {
        ordered.push(...byKind.cinnamon);
    }
    else if (desktop.includes('mate')) {
        ordered.push(...byKind.mate);
    }
    else if (desktop.includes('cosmic')) {
        ordered.push(...byKind.cosmic);
    }
    ordered.push(...byKind.fallback);
    for (const [bin, args] of ordered) {
        const resolved = findBin(bin);
        if (!resolved) {
            continue;
        }
        try {
            const child = cp.spawn(resolved, args, {
                detached: true,
                stdio: 'ignore',
            });
            child.on('error', () => { });
            child.unref();
            return true;
        }
        catch {
            // Try next command
        }
    }
    return false;
}
""".lstrip("\n")


def patch_ipc_handlers(src: str) -> tuple[str, dict[str, bool]]:
    """Patch notification and microphone system preferences handlers for Linux."""
    applied: dict[str, bool] = {
        "linux_notification_preferences": False,
        "linux_mic_preferences": False,
    }
    out = src

    # 1. Fix notification:open-system-preferences on Linux.
    notif_re = re.compile(
        r"(ipcMain\.handle\(['\"]notification:open-system-preferences['\"],\s*async\s*\(\)\s*=>\s*\{.*?"
        r"else if \(process\.platform === 'linux'\) \{)\s*"
        r"const \{ exec \} = .*?"
        r"for \(const command of commands\) \{\s*"
        r"try \{\s*exec\(command\);\s*return;[^\n]*\n\s*\}\s*catch \{\s*[^\n]*\n\s*\}\s*\}\s*"
        r"(\})",
        re.DOTALL,
    )
    if "__agyOpenLinuxSettings('notifications')" in out:
        applied["linux_notification_preferences"] = True
    else:
        new_out, n = notif_re.subn(
            r"\1\n            __agyOpenLinuxSettings('notifications');\n        \2",
            out,
            count=1,
        )
        if n == 1:
            out = new_out
            applied["linux_notification_preferences"] = True

    # 2. Add Linux branch to mic:open-system-preferences.
    mic_re = re.compile(
        r"(ipcMain\.handle\(['\"]mic:open-system-preferences['\"],\s*async\s*\([^)]*\)\s*=>\s*\{.*?"
        r"else if \(process\.platform === 'win32'\) \{\s*"
        r"await [^\n]*ms-settings:privacy-microphone[^\n]*\n\s*\})"
        r"(?!\s*else if \(process\.platform === 'linux'\))",
        re.DOTALL,
    )
    if "__agyOpenLinuxSettings('microphone')" in out:
        applied["linux_mic_preferences"] = True
    else:
        new_out, n = mic_re.subn(
            r"\1\n        else if (process.platform === 'linux') {\n"
            r"            __agyOpenLinuxSettings('microphone');\n"
            r"        }",
            out,
            count=1,
        )
        if n == 1:
            out = new_out
            applied["linux_mic_preferences"] = True

    if any(applied.values()) and "function __agyOpenLinuxSettings(" not in out:
        out = out.rstrip("\n") + "\n" + LINUX_SETTINGS_HELPER

    return out, applied


def patch_updater(src: str) -> tuple[str, dict[str, bool]]:
    """Disable broken AppImage-only auto-updater on non-AppImage Linux (RPM) installs."""
    applied: dict[str, bool] = {
        "linux_rpm_updater_background": False,
        "linux_rpm_updater_manual": False,
        "linux_rpm_updater_host_bridge": False,
    }
    out = src

    guard_cond = "process.platform === 'linux' && !process.env.APPIMAGE"

    # 1. Skip periodic background auto-update checks on non-AppImage Linux.
    bg_re = re.compile(
        r"(function startAutoUpdateChecks\(\) \{\s*"
        r"if \(periodicCheckInterval\) \{\s*return;\s*\})"
    )
    if "Skipping auto update checks (managed by system package manager)" in out:
        applied["linux_rpm_updater_background"] = True
    else:
        bg_replacement = (
            r"\1\n"
            f"    if ({guard_cond}) {{\n"
            "        console.log('[AutoUpdater] Skipping auto update checks (managed by system package manager).');\n"
            "        return;\n"
            "    }"
        )
        new_out, n = bg_re.subn(bg_replacement, out, count=1)
        if n == 1:
            out = new_out
            applied["linux_rpm_updater_background"] = True

    # 2. Handle manual "Check for Updates" cleanly instead of silently failing on missing APPIMAGE.
    manual_re = re.compile(
        r"(function checkForUpdates\(isManual = false\) \{\s*"
        r"isManualCheck = isManual;)"
    )
    if "Updates Managed by Package Manager" in out:
        applied["linux_rpm_updater_manual"] = True
    else:
        manual_replacement = (
            r"\1\n"
            f"    if ({guard_cond}) {{\n"
            "        broadcastState({ type: types_1.UpdateState.Idle });\n"
            "        updateMenuState(MenuUpdateStep.CheckForUpdates);\n"
            "        isManualCheck = false;\n"
            "        if (isManual) {\n"
            "            const win = (0, utils_1.getFocusedHubWindow)() ?? (0, utils_1.getHubWindows)()[0];\n"
            "            const options = {\n"
            "                type: 'info',\n"
            "                title: 'Updates Managed by Package Manager',\n"
            "                message: 'Updates for Antigravity are managed by your system package manager.',\n"
            "                detail: 'Run \"sudo dnf upgrade antigravity\" or use Discover / GNOME Software to check for updates.',\n"
            "                buttons: ['OK'],\n"
            "            };\n"
            "            if (win) {\n"
            "                void electron_1.dialog.showMessageBox(win, options);\n"
            "            }\n"
            "            else {\n"
            "                void electron_1.dialog.showMessageBox(options);\n"
            "            }\n"
            "        }\n"
            "        return;\n"
            "    }"
        )
        new_out, n = manual_re.subn(manual_replacement, out, count=1)
        if n == 1:
            out = new_out
            applied["linux_rpm_updater_manual"] = True

    # 3. Report applyHostUpdate() as unavailable on non-AppImage Linux so the LS does not trigger AppImageUpdater.
    host_re = re.compile(r"(function applyHostUpdate\(\) \{)")
    if f"function applyHostUpdate() {{\n    if ({guard_cond})" in out:
        applied["linux_rpm_updater_host_bridge"] = True
    else:
        host_replacement = (
            r"\1\n"
            f"    if ({guard_cond}) {{\n"
            "        return false;\n"
            "    }"
        )
        new_out, n = host_re.subn(host_replacement, out, count=1)
        if n == 1:
            out = new_out
            applied["linux_rpm_updater_host_bridge"] = True

    return out, applied


def compute_integrity(data: bytes) -> dict[str, Any]:
    """Compute Electron ASAR SHA-256 integrity metadata for a file's bytes."""
    full_hash = hashlib.sha256(data).hexdigest()
    blocks: list[str] = []
    if len(data) == 0:
        blocks.append(full_hash)
    else:
        for i in range(0, len(data), BLOCK_SIZE):
            blocks.append(hashlib.sha256(data[i : i + BLOCK_SIZE]).hexdigest())
    return {
        "algorithm": "SHA256",
        "hash": full_hash,
        "blockSize": BLOCK_SIZE,
        "blocks": blocks,
    }


def read_asar(path: str) -> tuple[dict[str, Any], int, bytes]:
    """Read an ASAR archive and return (header_dict, data_base_offset, raw_bytes)."""
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < 16:
        raise ValueError(f"ASAR file too small: {path}")
    u0, header_size, _payload_size, str_len = struct.unpack("<IIII", raw[:16])
    if u0 != 4:
        raise ValueError(f"Unexpected ASAR pickle size prefix {u0} in {path}")
    header = json.loads(raw[16 : 16 + str_len].decode("utf-8"))
    data_base = 8 + header_size
    return header, data_base, raw


def lookup_node(header: dict[str, Any], rel_path: str) -> dict[str, Any] | None:
    """Resolve a POSIX relative path inside an ASAR header tree."""
    node: dict[str, Any] = header
    for part in rel_path.split("/"):
        files = node.get("files")
        if not isinstance(files, dict) or part not in files:
            return None
        node = files[part]
    return node


def write_asar(
    path: str,
    orig_header: dict[str, Any],
    data_base: int,
    orig_raw: bytes,
    replacements: dict[str, bytes],
) -> None:
    """Repack an ASAR archive with replaced file payloads, preserving all other metadata."""
    new_header = copy.deepcopy(orig_header)
    chunks: list[bytes] = []
    offset = 0

    def walk(node: dict[str, Any], prefix: str = "") -> None:
        nonlocal offset
        for name, info in node.get("files", {}).items():
            rel = f"{prefix}/{name}" if prefix else name
            if "files" in info:
                walk(info, rel)
            elif info.get("unpacked"):
                continue
            elif "offset" in info:
                if rel in replacements:
                    payload = replacements[rel]
                    info["size"] = len(payload)
                    if "integrity" in info:
                        info["integrity"] = compute_integrity(payload)
                else:
                    orig_off = data_base + int(info["offset"])
                    orig_size = int(info["size"])
                    payload = orig_raw[orig_off : orig_off + orig_size]
                info["offset"] = str(offset)
                chunks.append(payload)
                offset += len(payload)

    walk(new_header)

    header_json = json.dumps(new_header, separators=(",", ":")).encode("utf-8")
    str_len = len(header_json)
    pad_len = (4 - (str_len % 4)) % 4
    padded_str_len = str_len + pad_len
    payload_size = 4 + padded_str_len
    header_size = 4 + payload_size

    prefix = struct.pack("<IIII", 4, header_size, payload_size, str_len)
    target_dir = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(prefix=".app.asar.", dir=target_dir)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(prefix)
            out.write(header_json)
            if pad_len:
                out.write(b"\x00" * pad_len)
            for chunk in chunks:
                out.write(chunk)
        os.chmod(tmp_path, os.stat(path).st_mode & 0o777)
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def patch_asar(asar_path: str, strict: bool = False) -> dict[str, bool]:
    """Apply all patches to an ASAR archive in-place and return patch status map."""
    header, data_base, raw = read_asar(asar_path)
    replacements: dict[str, bytes] = {}
    results: dict[str, bool] = {}

    file_patchers = [
        ("dist/ipcHandlers.js", patch_ipc_handlers),
        ("dist/updater.js", patch_updater),
    ]

    for rel_path, patcher in file_patchers:
        info = lookup_node(header, rel_path)
        if not info or "offset" not in info or info.get("unpacked"):
            print(f"[patch-asar] warning: {rel_path} not found in {asar_path}", file=sys.stderr)
            continue
        start = data_base + int(info["offset"])
        end = start + int(info["size"])
        orig_text = raw[start:end].decode("utf-8")
        patched_text, file_results = patcher(orig_text)
        results.update(file_results)
        for name, ok in file_results.items():
            status = "applied" if ok else "skipped (pattern not found)"
            print(f"[patch-asar] {name}: {status}", file=sys.stderr)
        if patched_text != orig_text:
            replacements[rel_path] = patched_text.encode("utf-8")

    if strict and (not results or not all(results.values())):
        missing = [k for k, v in results.items() if not v]
        raise RuntimeError(f"Required patches did not apply: {missing or 'no targets found'}")

    if replacements:
        write_asar(asar_path, header, data_base, raw, replacements)
        print(f"[patch-asar] repacked {asar_path} ({len(replacements)} file(s) updated)", file=sys.stderr)
    else:
        print(f"[patch-asar] no changes written to {asar_path}", file=sys.stderr)

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Patch Linux desktop bugs in Antigravity app.asar")
    parser.add_argument("asar", help="Path to resources/app.asar")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with non-zero exit code if any patch does not match",
    )
    args = parser.parse_args(argv)
    patch_asar(args.asar, strict=args.strict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
