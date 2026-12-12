---
name: cli-tool-distribution
description: Packaging and publishing Python CLI tools (not windowed desktop apps) — a PyPI package via pyproject.toml/entry_points, a single binary via PyInstaller, versioning, publishing via twine/GitHub Actions. Use whenever asked "how do I publish a CLI tool", "how do I build a single .exe without installing Python", a pip package with a command on PATH, choosing between PyPI-only and a standalone binary, CI for releasing a Python package.
---

# Distributing Python CLI tools

## Scope of this skill

Only about **CLI tools without a graphical window** (`mytool scan` in the
terminal, `--json` for CI integrations) — installed via `pip install`
and/or run as a standalone `.exe`/binary. A desktop app with a window,
installer, signing, and auto-update → `local-ai-app-packaging`, which has
different build mechanics (MSI/dmg/AppImage, code signing, notarization). If
the tool is both (CLI + an optional GUI on top of the same logic) — read both skills, they don't overlap
in build mechanics.

## Critical rule: two audiences — two different delivery methods

A CLI tool almost always needs to be distributed via **two parallel
paths**, not just one:

| Audience | Method | Why exactly this one is required |
|---|---|---|
| Python developers who already have a project env/venv | `pip install mytool` | The expected method for this audience, fits into `requirements.txt`/CI pipelines of other projects |
| Users without Python at all, one-off runs, a CI container without a pre-installed interpreter | Standalone `.exe`/binary (PyInstaller) | `pip install` is a barrier to entry for them — the whole point of an environment-check utility breaks if it itself needs a Python environment set up first |

Don't treat one path as a substitute for the other — they cover different scenarios.

---

## Path 1: PyPI package

### Minimal structure (modern standard — `pyproject.toml`, not `setup.py`)

```
mytool/
  pyproject.toml
  src/mytool/
    __init__.py
    cli.py
    probes/
  tests/
```

Key `pyproject.toml` fields:

```toml
[project]
name = "mytool"
version = "0.1.0"          # see versioning below
dependencies = [...]
requires-python = ">=3.10"

[project.scripts]
mytool = "mytool.cli:main"   # gives you the `mytool` command on PATH after pip install

[build-system]
requires = ["hatchling"]          # or setuptools/poetry-core/pdm-backend — any modern backend
build-backend = "hatchling.build"
```

`[project.scripts]` is what turns the package from an "importable
library" into a "terminal command"; without this section `pip install mytool`
will install the module but won't create an executable `mytool` command.

### Publishing

Publishing is irreversible (a PyPI name or version cannot be reused):
run any upload in steps 2-4 only with the user's explicit approval for
that specific upload.

1. `<env-python> -m build` — builds `sdist` + `wheel` into `dist/`.
2. **TestPyPI first** (`twine upload --repository testpypi dist/*`) —
   verify that the package installs and the command works before publishing
   to the real PyPI: a package name on PyPI **cannot be reused** after
   the release is deleted, a mistake in the first publish costs more than
   on most other registries.
3. Production `twine upload dist/*`, authentication — a **PyPI API token**
   (`pypi-...`), not an account password: passwords for uploading
   PyPI packages are disabled, tokens only.
4. In CI (GitHub Actions) — **Trusted Publishing** (OIDC, no
   token stored in repository secrets at all) — for a new project it's
   preferable to set this up from scratch rather than start with a token
   in GitHub Secrets and migrate to Trusted Publishing later.

---

## Path 2: Standalone binary (PyInstaller)

```bash
pyinstaller --onefile --name mytool src/mytool/cli.py
```

Pitfalls almost guaranteed to surface specifically for an AI/torch stack:

- **`--onefile` unpacks itself into a temp folder on every run** —
  unnoticeable for a lightweight CLI, but startup time can become noticeable
  if the bundled dependencies are heavy. (Pulling torch and the like into a
  standalone binary usually isn't needed for an environment-check utility
  anyway — it checks **someone else's** environment, it doesn't need its own
  ML stack.) For an environment-check utility this is actually an argument **against** linking
  torch/ctranslate2 into the binary itself — it should keep working precisely
  when the user's stack is broken.
- **Hidden imports**: PyInstaller builds the dependency graph via static
  analysis and may not see dynamic `importlib.import_module(...)`
  (typical for a probe architecture where "each probe is a separate module,
  loaded by name") — requires an explicit `--hidden-import` for every
  probe module, or `hiddenimports=[...]` in the `.spec` file. A forgotten probe
  silently won't make it into the build — test the actual built `.exe`, not just
  `<env-python> -m mytool`.
- **Antivirus false positives**: single-file PyInstaller binaries
  without a digital signature often trigger Windows Defender/SmartScreen as
  suspicious (the same reputation mechanism as EXE installers, see
  `local-ai-app-packaging` → Windows section) — signing the standalone CLI
  with the same code-signing certificate as the desktop version, if you already have one,
  is cheaper than getting a separate one.
- Build **on the target OS**, don't cross-compile — PyInstaller builds
  a binary for whichever OS/architecture the build process itself is running on.
  For Windows+macOS+Linux you need three separate jobs in the CI matrix, not one.

---

## Versioning

- **SemVer** (`MAJOR.MINOR.PATCH`) — the expected standard for a CLI used
  in CI pipelines: `MAJOR` — breaks the `--json` output schema or
  signature format, `MINOR` — new probes/flags without breaking old ones, `PATCH` —
  a signature/bug fix without changing the interface.
- If `--json` output is a public contract (and for CI integration it
  becomes one immediately) — version the **output schema separately** from
  the package version (`"schema_version": 1` inside the JSON itself), so you can
  fix bugs in the tool without breaking parsers on the user's side.
- The single source of truth for the version — `pyproject.toml` (`[project].version`)
  or dynamic via `hatch-vcs`/`setuptools-scm` (version from a git tag) —
  don't duplicate the version number by hand across multiple files, it drifts fast.

---

## What NOT to do

- Don't publish the first version straight to the real PyPI without going through
  TestPyPI first — the name can't be reused after a mistake.
- Don't store the PyPI token as a plaintext password in the CI config — a repository
  secret at minimum, Trusted Publishing (OIDC) as the goal.
- Don't link the heavy ML stack (torch etc.) into the environment-check binary itself
  "for simplicity" — the tool loses its purpose if it requires a working torch
  in order to diagnose a broken torch.
- Don't assume that `<env-python> -m mytool` working means the built
  PyInstaller binary also works: hidden imports of probe modules break
  silently specifically in the build — test the final artifact.
- Don't cross-compile PyInstaller — build on each target OS separately.

## Next

- A desktop version with a window on top of the same logic (if a GUI gets added) →
  `local-ai-app-gui` + `local-ai-app-packaging`.
- How to test the probe modules themselves without real hardware for every platform →
  `hardware-dependent-testing`.
