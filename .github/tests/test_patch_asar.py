import hashlib
import importlib.util
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("patch_asar", ROOT / "patch-asar.py")
assert SPEC is not None and SPEC.loader is not None
patch_asar = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(patch_asar)

SAMPLE_IPC_HANDLERS = """\
"use strict";
function registerIpcHandlers() {
    electron_1.ipcMain.handle('notification:open-system-preferences', async () => {
        if (process.platform === 'darwin') {
            void electron_1.shell.openExternal('x-apple.systempreferences:com.apple.preference.notifications');
        }
        else if (process.platform === 'win32') {
            void electron_1.shell.openExternal('ms-settings:notifications');
        }
        else if (process.platform === 'linux') {
            const { exec } = await Promise.resolve().then(() => __importStar(require('child_process')));
            const commands = [
                'gnome-control-center notifications',
                'systemsettings kcm_notifications',
                'xfce4-notifyd-config',
                'gnome-control-center',
                'systemsettings',
            ];
            for (const command of commands) {
                try {
                    exec(command);
                    return; // If one command executes without immediate error, assume success for now
                }
                catch {
                    // Try next
                }
            }
        }
    });
    electron_1.ipcMain.handle('mic:open-system-preferences', async (event) => {
        if (process.platform === 'darwin') {
            await (0, externalUrl_1.openExternalSafely)('x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone', 'confirmed');
        }
        else if (process.platform === 'win32') {
            await (0, externalUrl_1.openExternalSafely)('ms-settings:privacy-microphone', 'confirmed');
        }
    });
}
"""

SAMPLE_UPDATER = """\
"use strict";
function startAutoUpdateChecks() {
    if (periodicCheckInterval) {
        return;
    }
    console.log('[AutoUpdater] Starting auto update checks');
    checkForUpdates();
    periodicCheckInterval = setInterval(checkForUpdates, CHECK_INTERVAL_MS);
}
function checkForUpdates(isManual = false) {
    isManualCheck = isManual;
    electron_updater_1.autoUpdater.checkForUpdates().catch((err) => {
        console.error('[AutoUpdater] Failed to check for updates:', err.message);
    });
}
function applyHostUpdate() {
    const state = getLastState();
    switch (state.type) {
        default:
            checkForUpdates();
            return true;
    }
}
"""


def build_test_asar(path: Path, files: dict[str, bytes]) -> None:
    """Build a minimal valid ASAR archive with integrity metadata."""
    root: dict = {"files": {}}
    chunks: list[bytes] = []
    offset = 0
    for rel, content in files.items():
        parts = rel.split("/")
        node = root
        for part in parts[:-1]:
            node = node["files"].setdefault(part, {"files": {}})
        node["files"][parts[-1]] = {
            "size": len(content),
            "offset": str(offset),
            "integrity": patch_asar.compute_integrity(content),
        }
        chunks.append(content)
        offset += len(content)

    # Include an unpacked directory entry to verify unpacked metadata survives repacking.
    root["files"]["native.node"] = {"size": 123, "unpacked": True}

    header_json = json.dumps(root, separators=(",", ":")).encode("utf-8")
    str_len = len(header_json)
    pad_len = (4 - (str_len % 4)) % 4
    payload_size = 4 + str_len + pad_len
    header_size = 4 + payload_size
    prefix = struct.pack("<IIII", 4, header_size, payload_size, str_len)
    with open(path, "wb") as f:
        f.write(prefix)
        f.write(header_json)
        if pad_len:
            f.write(b"\x00" * pad_len)
        for chunk in chunks:
            f.write(chunk)


class PatchAsarTests(unittest.TestCase):
    def test_patches_apply_repack_and_are_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            asar_path = Path(tmp) / "app.asar"
            icon_bytes = b"\x89PNG\r\n\x1a\nfake-icon-bytes"
            build_test_asar(
                asar_path,
                {
                    "icon.png": icon_bytes,
                    "dist/ipcHandlers.js": SAMPLE_IPC_HANDLERS.encode("utf-8"),
                    "dist/updater.js": SAMPLE_UPDATER.encode("utf-8"),
                },
            )

            results = patch_asar.patch_asar(str(asar_path), strict=True)
            self.assertTrue(all(results.values()))
            self.assertEqual(
                set(results.keys()),
                {
                    "linux_notification_preferences",
                    "linux_mic_preferences",
                    "linux_rpm_updater_background",
                    "linux_rpm_updater_manual",
                    "linux_rpm_updater_host_bridge",
                },
            )

            # Verify header alignment, integrity hashes, untouched files, and unpacked entries.
            header, data_base, raw = patch_asar.read_asar(str(asar_path))
            self.assertTrue(header["files"]["native.node"]["unpacked"])

            icon_info = patch_asar.lookup_node(header, "icon.png")
            assert icon_info is not None
            got_icon = raw[data_base + int(icon_info["offset"]) : data_base + int(icon_info["offset"]) + int(icon_info["size"])]
            self.assertEqual(got_icon, icon_bytes)
            self.assertEqual(
                icon_info["integrity"]["hash"], hashlib.sha256(icon_bytes).hexdigest()
            )

            for rel in ("dist/ipcHandlers.js", "dist/updater.js"):
                info = patch_asar.lookup_node(header, rel)
                assert info is not None
                payload = raw[data_base + int(info["offset"]) : data_base + int(info["offset"]) + int(info["size"])]
                self.assertEqual(info["integrity"]["hash"], hashlib.sha256(payload).hexdigest())
                self.assertEqual(info["integrity"]["blocks"], [hashlib.sha256(payload).hexdigest()])

            # Second run must be idempotent and leave file unchanged.
            before = asar_path.read_bytes()
            second = patch_asar.patch_asar(str(asar_path), strict=True)
            self.assertTrue(all(second.values()))
            self.assertEqual(asar_path.read_bytes(), before)

    def test_non_strict_skips_unmatched_upstream_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            asar_path = Path(tmp) / "app.asar"
            build_test_asar(
                asar_path,
                {
                    "dist/ipcHandlers.js": b"// already fixed upstream\n",
                    "dist/updater.js": b"// refactored upstream\n",
                },
            )
            before = asar_path.read_bytes()
            results = patch_asar.patch_asar(str(asar_path), strict=False)
            self.assertFalse(any(results.values()))
            self.assertEqual(asar_path.read_bytes(), before)

            with self.assertRaises(RuntimeError):
                patch_asar.patch_asar(str(asar_path), strict=True)


if __name__ == "__main__":
    unittest.main()
