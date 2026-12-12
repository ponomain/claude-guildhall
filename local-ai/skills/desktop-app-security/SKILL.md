---
name: desktop-app-security
description: Security audit of desktop-specific mechanisms — inter-process IPC, nodeIntegration/contextIsolation in Electron, permissions/capabilities in Tauri, Content Security Policy, auto-update integrity, on-disk secret storage, deep link/custom protocol handling. Use this whenever asked about the security of an Electron/Tauri application, "can this IPC channel be trusted," configuring CSP, securely storing API keys on desktop, checking the updater before release.
---

# Desktop framework security (Electron / Tauri)

## Scope of this skill

Only mechanisms specific to desktop frameworks. General code/dependency
audit → `appsec-code-audit`. AI-specific concerns (prompt injection, model
supply chain) → `ai-app-security`. The mechanics of signing/notarizing the
distributable itself → `local-ai-app-packaging` — this skill covers the
integrity of the **update process** as an attack surface, not how to
physically sign the installer.

---

## Highest impact: auto-update channel integrity

If the updater downloads and installs a new version without verifying a
signature — this is the single point of failure whose compromise gives
RCE **on every user's machine** running the application, not just one
person's. This is systemically more dangerous than most point
vulnerabilities in the code.
- Check: the updater verifies a **cryptographic signature** of the
  update, not just the HTTPS delivery channel (HTTPS protects against
  network MITM, but not against a compromised distribution server/CDN).
- `electron-updater` and the Tauri updater support signature
  verification out of the box — check that it's actually enabled and
  that the signing key doesn't live in the same repository as the code.

---

## Electron

| Setting | Required value | Why |
|---|---|---|
| `contextIsolation` | `true` | Isolates the preload script's context from the web page's context — without this, a compromised renderer (e.g. via XSS in displayed content) gets direct access to Node.js APIs |
| `nodeIntegration` | `false` | The renderer must not have direct access to Node.js — the entire bridge to system capabilities must go through an explicitly described preload + IPC |
| `sandbox` | `true` (where possible) | Additional OS-level isolation of the renderer process |
| `remote` module | do not use | An outdated and insecure way for the renderer to access the main process, officially not recommended |
| Loaded content | trusted sources only, no arbitrary `loadURL` driven by external input | Otherwise the renderer can load an arbitrary page with the full access you granted it |

**IPC channels**: the main process must treat messages from the renderer
as **untrusted input**, even in your own application — if the renderer
is compromised (e.g. via XSS in displayed AI-generated content, see
`ai-app-security` → improper output handling), it can send arbitrary IPC
messages. Validate the type/range/format of every parameter on the main
side, don't rely on "it's my own renderer that sent this."

## Tauri

| Mechanism | What to check |
|---|---|
| Capabilities / permissions | Every command (`#[tauri::command]`) must be granted the minimum necessary set of permissions in the config, not a broad allow-all "for developer convenience" left in the production build |
| Command input validation | The Rust side is more secure by default than Node in Electron, but that doesn't exempt it from validating arguments coming from the webview — the same "webview is an untrusted boundary" principle applies |
| CSP | Configured in `tauri.conf.json`, must be set explicitly, not left as default/empty |
| Shell plugin / arbitrary command execution | If `tauri-plugin-shell` is used — allowlist specific binaries/arguments, never allow executing an arbitrary command line assembled from user input |

---

## On-disk secret storage

An application storing API keys, tokens, or other secrets in:
- a plain JSON/config file in the user's directory — insecure, the file
  is readable by any process with the user's disk access;
- environment variables hardcoded into the launch script — the same
  issue, plus the risk of leakage via process dumps.

The correct approach is native OS storage via a unified cross-platform
API (e.g. `keytar`-like libraries or your own wrappers over Keychain on
macOS, Credential Manager on Windows, Secret Service/libsecret on
Linux). If this isn't applicable to a particular piece of data (e.g. a
model cache isn't a secret) — don't over-engineer it, encryption is
needed specifically for secrets and potentially sensitive user data, not
for everything indiscriminately.

---

## Deep link / custom protocol handlers

If the application registers its own URL scheme (`myapp://...`) — this
entry point is **accessible from the browser and other applications**,
meaning it's just as much an attack surface as a public API:
- Validate and sanitize all parameters received via deep link before
  using them for in-app navigation, opening files, or passing them into
  IPC.
- Don't trust the origin of a deep link — any website can attempt to
  invoke the registered scheme.

---

## What NOT to do

- Don't leave `nodeIntegration: true`/`contextIsolation: false` "for
  development convenience" in a configuration that could end up in a
  release build — if dev/prod need different behavior, separate the
  configs explicitly.
- Don't consider the Tauri Rust side secure by default just because it
  isn't JS — command input validation is still mandatory.
- Don't rely on HTTPS alone as proof of update integrity — signature
  verification is required.
- Don't store secrets in on-disk files without a wrapper over the OS
  keychain, if there's a technical possibility of using one.

## Next

- General code/dependency audit → `appsec-code-audit`.
- AI-specific concerns (handling model output that affects XSS risk in a WebView) → `ai-app-security`.
- The mechanics of signing the installer itself → `local-ai-app-packaging`.
