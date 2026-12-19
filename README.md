# Google Antigravity 2.0 Agentic Platform - Now on Fedora Linux

Unofficial Fedora RPM packaging and COPR automation for the **Antigravity** Electron desktop application (`x86_64` and `aarch64`, not the IDE). Comes from the Linux tarballs available here: https://antigravity.google/download#antigravity-2 . Generally up to date with Google's official links.

COPR repo: <https://copr.fedorainfracloud.org/coprs/karanshukla/agy_fedora_unofficial/>

## Install

```bash
sudo dnf copr enable karanshukla/agy_fedora_unofficial
sudo dnf install antigravity
```

Alternatively, download the COPR-signed `.x86_64.rpm` or `.aarch64.rpm` directly from [GitHub Releases](https://github.com/karanshukla/agy_fedora_unofficial/releases) and install it with `sudo dnf install ./antigravity-*.$(uname -m).rpm`.

To pass extra Electron/Chromium flags (in addition to the default `--ozone-platform-hint=auto`), add one flag per line to `~/.config/antigravity-flags.conf`.

### Fedora/Linux fixes included in the RPM

During `%build`, `patch-asar.py` applies targeted Linux integration fixes to `resources/app.asar`:

- **Notification & microphone system preferences:** detects the active desktop environment (`XDG_CURRENT_DESKTOP` / `DESKTOP_SESSION`) and verifies binaries on `PATH` before launching settings (e.g., KDE `systemsettings kcm_notifications` / `kcm_pulseaudio`, GNOME `gnome-control-center`, XFCE, COSMIC, etc.).
- **Package-managed updates:** disables upstream's AppImage-only background auto-updater on RPM installs and shows a `dnf` / Discover / GNOME Software update prompt on manual "Check for Updates".

## How it updates

`.github/workflows/copr.yml` runs every 6 hours:

1. `latest-version.sh` queries upstream's Linux x64 update manifest (`latest-x64-linux.yml`) for the latest version and GCS artifact URL. Upstream has no arm64 manifest; the arm64 tarball sits in the same release folder under `linux-arm/`.
2. If COPR (`karanshukla/agy_fedora_unofficial`) has no build for `<version>-<RELEASE>` yet, `make-srpm.sh` downloads both tarballs, verifies the version embedded in each `resources/app.asar` matches the manifest, updates `antigravity.spec`, and builds one `.src.rpm` carrying both. The spec unpacks the tarball for the build arch.
3. `copr-cli` submits the SRPM to COPR for all enabled chroots (`fedora-44-x86_64`, `fedora-45-x86_64`, `fedora-44-aarch64`, `fedora-45-aarch64`).

## Local builds

Both scripts fetch the latest x64 and arm64 tarballs from upstream when given none, or take both as local paths or URLs.

Build an SRPM (for COPR upload):

```bash
./make-srpm.sh out
./make-srpm.sh out ~/Downloads/Antigravity-x64.tar.gz ~/Downloads/Antigravity-arm64.tar.gz
```

Or build both the SRPM and an installable RPM for this machine's arch:

```bash
./build.sh
sudo dnf install ./rpmbuild/RPMS/$(uname -m)/antigravity-*.rpm
```

## Maintenance

- **Packaging changed (same upstream version):** bump `RELEASE` (`1` -> `2`) and push to `main`.
- **COPR token:** contact the maintainer Karan Shukla

See [SECURITY.md](SECURITY.md) for what is checked and what is trusted.

## License

MIT. Antigravity is proprietary Google code. This wrapper and automation is MIT licensed. 
