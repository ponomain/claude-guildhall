---
name: local-ai-app-packaging
description: Packaging, signing, notarization, and distribution of desktop applications with local AI models on Windows/macOS/Linux — installers, code signing, auto-update, delivery of large model weights. Always use this for any question about building an installer, signing a .app/.exe, macOS notarization/Gatekeeper, AppImage/deb/rpm/Flatpak, app auto-update, and phrasings like "how do I ship the app," "how do I sign the build," "users see a warning during install," "where do I put the model weights."
---

# Packaging and distributing local AI applications

## Skill scope

This skill covers the final build, signing, and delivery of the finished
application. Choosing the AI runtime and model → `local-ai-runtime`.
Choosing the GUI framework and its built-in build tools (electron-builder,
Tauri bundler) → `local-ai-app-gui`; this skill describes only the
universal principles that apply regardless of framework.

## Critical rule: prices, specific tooling versions, and store requirements are volatile

Certificate costs, exact CLI command steps, and store rules change.
**Verify via web search before quoting a specific Apple Developer Program
subscription price, an Xcode/notarytool version, or the current Microsoft
SmartScreen requirements.** Don't fabricate figures — mark them as
`[VERIFY]`.

---

## Installer matrix by OS

| OS | Format | Tools | Notes |
|---|---|---|---|
| Windows | MSI / EXE | WiX Toolset, Inno Setup, NSIS | MSIX is Microsoft's modern format for new projects, but its compatibility with auto-update outside the Store is less flexible than a classic EXE installer |
| macOS | .app inside .dmg or .pkg | `codesign`, `notarytool`, `stapler` (Xcode CLI tools) | .dmg — for manual installation/public distribution, .pkg — for MDM/enterprise distribution |
| Linux | AppImage, .deb, .rpm, Flatpak, Snap | depends on the target distro audience | AppImage — the simplest "single file, no install" path, deb/rpm — if targeting specific distros, Flatpak — if sandboxing and a single update point via Flathub matter |

Confirm with the user which Linux audience is targeted (Ubuntu/Fedora/an
arbitrary distro) before recommending a specific format — there's no single
standard.

---

## macOS: signing and notarization — a mandatory path for distribution outside the App Store

Starting with Catalina, Gatekeeper by default requires that software
distributed outside the Mac App Store be signed with a Developer ID and
notarized by Apple — otherwise the user sees a warning about an unidentified
developer or an outright refusal to open the app. Notarization does not
replace code signing: the application and installer must still be signed
with a valid Apple Developer ID certificate, and notarization is Apple's
separate, additional automated check so users can be confident the software
doesn't contain known malware.

Sequence:
1. Sign the binary with **Hardened Runtime** (`codesign --options runtime`)
   — this is a separate requirement specifically for notarization, not the
   same thing as regular signing.
2. Submit the signed `.app`/`.pkg`/`.dmg` to Apple Notary Service — only
   with the user's explicit approval for that specific submission (the
   binary leaves the machine).
3. On success — **stapling**: attaching the notarization ticket to the
   artifact so Gatekeeper can verify it offline, without contacting Apple's
   servers at the moment the user launches it.

An active paid Apple Developer Program account is required — without it,
Developer ID signatures don't exist. For CI/CD, App Store Connect API keys
are the preferred approach over an app-specific password — this is a more
modern and more secure notarization authentication path.

**For .dmg/.zip** (public distribution), Developer ID + notarize + staple
is usually sufficient.
**For .pkg** (MDM/enterprise distribution) — same principle, but the
package is signed with a separate certificate type (Developer ID
Installer, not Application).

---

## Windows: signing without mandatory "notarization," but with a reputation barrier

Windows doesn't require Apple-style notarization, but SmartScreen blocks or
warns about unverified executables until the signing certificate
accumulates enough reputation (download volume over time) — this applies
to both regular and EV certificates, though EV lowers the threshold. Verify
the exact conditions and current certificate prices via a current search —
this changes.

## Linux: OS-level signing is not required

There's no Gatekeeper equivalent; trust is determined by the distribution
channel (an official distro repository, Flathub, GitHub Releases with a
checksum). For AppImage, the reasonable minimum is publishing SHA256
checksums alongside the release so the user can manually verify integrity.

---

## Model weights — don't naively bundle them inside the installer

Model weights range from hundreds of megabytes to tens of gigabytes.
Packing them into the installer body is almost always wrong:

- **Download-on-first-launch**: the installer delivers only the
  application; weights are downloaded on first launch with a progress bar
  and a **checksum verification** after download (mandatory — don't skip
  this check, otherwise a corrupted/tampered download goes unnoticed).
- The download must be **resumable** — local applications often run on
  unstable or limited connections.
- Store the model cache in the OS's standard per-application user-data
  directory, not next to the executable (which may be in a
  write-protected `Program Files`/`/Applications`):
  - Windows: `%LOCALAPPDATA%\<AppName>`
  - macOS: `~/Library/Application Support/<AppName>`
  - Linux: `~/.local/share/<AppName>` (respect `XDG_DATA_HOME` if set)
- If the model is replaceable/updatable separately from the app itself,
  version it independently of the app version, so that a code auto-update
  doesn't unnecessarily drag along extra gigabytes of weights.

---

## Auto-update

| Stack | Mechanism |
|---|---|
| Electron | `electron-updater` — the industry standard: diff updates, staged rollout, GitHub Releases integration, built-in signature support for Windows/macOS |
| Tauri v2 | Built-in updater, but downloads the **full binary**, not a diff — for typically small Tauri builds this is usually acceptable, but measure the actual size and download time on your own builds, don't take it for granted |
| Custom stack (KMP/native) | No ready-made solution — you'll need your own version-check service plus signed binary delivery; budget this as a separate line item of work, not "it'll somehow work itself out" |

---

## What NOT to do

- Don't publish a macOS build without notarization on a "we'll sign it
  later" basis — without it, the app will either fail to open for the
  user or require manually bypassing Gatekeeper, which for an ordinary
  user is equivalent to "doesn't work."
- Don't bundle model weights into the installer by default — first
  explicitly confirm with the user that the size and offline-first-launch
  requirement justify this exception to the general
  download-on-first-launch rule.
- Don't skip checksum verification after resuming a model-weight download.
- Don't quote exact Apple Developer Program / EV certificate prices
  without a fresh check — these figures change.

## Next

- Which runtime and weight format to package → `local-ai-runtime`.
- How to set up the model download progress UI without blocking on
  inference → `local-ai-app-gui`.
