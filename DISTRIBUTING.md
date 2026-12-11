# Sharing Press Box so anyone can download it

This is for you, the person maintaining Press Box. Players just download a zip from the Releases page (see README).

GitHub builds the apps for you: Windows, Apple-silicon Macs and Intel Macs, on GitHub's own machines, every time you
publish a new version. You never need a Windows PC.

## One-time setup

1. **Make a GitHub repository for the code**, separate from any repository your site is published to. On
   <https://github.com/new>: name it (for example `press-box`), make it **Public** (Actions minutes are free for
   public repositories), and leave every "Initialize" box unticked.
2. **Upload the code.** From the Press Box folder, with [git](https://git-scm.com/downloads) installed:

   ```bash
   git init -b main
   git add .
   git commit -m "Press Box 1.0.0"
   git remote add origin https://github.com/<you>/press-box.git
   git push -u origin main
   ```

   `.gitignore` keeps your own saves' data, built sites, `press.json` and `secrets.json` out of the repository. Run
   `git status` before the commit to be sure.
3. **Pick a license** so others know what they may do with it: on GitHub, **Add file > Create new file**, name it
   `LICENSE`, and choose a template (MIT is the usual permissive choice).

## Releasing a version

1. Set the version in `pressbox/__init__.py` (`__version__ = "1.0.1"`) and commit.
2. Tag and push:

   ```bash
   git tag v1.0.1
   git push origin main v1.0.1
   ```

3. The **Build apps** workflow (`.github/workflows/build.yml`) runs. In about 10 minutes, **Releases** on the
   repository has `PressBox-Windows.zip`, `PressBox-Mac-AppleSilicon.zip` and `PressBox-Mac-Intel.zip`. Add release
   notes there if you like. The README's download link always points to the newest release.

Every push to `main` also builds the apps, without a release: open the run under **Actions** and download them from
**Artifacts**. That's the way to try a build before tagging it.

If GitHub ever retires one of the runner names in the workflow (`windows-latest`, `macos-latest`, `macos-15-intel`), the
run fails with a message saying so. Change the name to the one GitHub suggests.

## The security warnings people will see

The apps aren't code-signed, so on first launch:

- **Windows** SmartScreen shows "Windows protected your PC": **More info > Run anyway**.
- **macOS** says it can't check the app for malicious software: **System Settings > Privacy & Security > Open Anyway**.

The README tells players how to get past both. To make the warnings go away you'd need:

- **macOS:** an Apple Developer account ($99 a year) to sign and notarize the app. Add the signing steps to the workflow
  with your certificate stored as a repository secret.
- **Windows:** a code-signing certificate, or Azure Trusted Signing (a monthly fee). SmartScreen also stops warning
  once enough people have downloaded the same file.

## Updates for players

There's no auto-updater: players download the new zip and replace the app. Their settings, saves' data and sites are
kept in Press Box's own folder, not in the app, so nothing is lost. After an update, Press Box rebuilds each site with
the new version the next time that save changes, or right away with **Rebuild now** on the dashboard.
