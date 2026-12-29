"""claude-guildhall installer (Windows, Python 3.12+, standard library only, no network).

Order: checks, parts, exclusions, skill settings, danger card, plan, "yes", files, exclude/setup, guard self-check,
settings.json, manifest. A failure after the first file write puts every file back; exclusions stay.
`onFailure: block` never goes on Edit|Write|NotebookEdit. Behaviour and exit codes: docs/install-common.md.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True  # keep the repository free of __pycache__

import argparse  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402

REPO = Path(__file__).resolve().parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))  # `python -I install.py` does not add the script folder

from guildhall_setup import manifest as mf  # noqa: E402
from guildhall_setup import parts as parts_mod  # noqa: E402
from guildhall_setup import plan as plan_mod  # noqa: E402
from guildhall_setup import settings as st  # noqa: E402
from guildhall_setup.render import UnsafePathError, check_path  # noqa: E402

EXIT_OK, EXIT_FAIL, EXIT_ARGS, EXIT_CANCEL = 0, 1, 2, 3
# Below this version the analysts' frontmatter hook barrier is applied unreliably.
MIN_CLAUDE = (2, 1, 295)
# Exec-form hooks need `args` (2.1.139); older versions would start python.exe without the script,
# so no hook would work: refused, not just warned.
MIN_CLAUDE_HOOK_ARGS = (2, 1, 139)
# `onFailure: block` is documented from 2.1.295; whether older versions reject the key is not
# verified, so below it the guard is written failing open.
MIN_CLAUDE_ON_FAILURE = (2, 1, 295)
GUARD_SCRIPT = "github_guard.py"
# Harmless input for the pre-connect self-check of github_guard: must produce no output and exit 0.
GUARD_PROBE = {"session_id": "00000000-0000-4000-8000-00000000c0de", "hook_event_name": "PreToolUse",
               "tool_name": "Bash", "tool_input": {"command": "echo guildhall-install-check"}}
DESCRIPTIONS = {
    "jvm": "11 JVM agents, 8 skills, COMMERCIAL.md, /jvm, /memorize, /memorize-clear, /commit",
    "local-ai": "10 local-AI agents, 15 skills, shared rules, /local-ai, /memorize, /memorize-clear, /commit",
    "llm-app": "2 Python LLM-app agents, 4 skills (incl. ai-app-security), /commit; no hooks",
    "web": "2 JS/TS web agents, the ai-app-security skill, /commit; no hooks",
    "logging": "hooks that log prompts and subagent runs, /privacy, /retro-review, /review-reminder, retro-analyst",
    "guard": "github_guard: asks before GitHub writes; skill_guard: asks before skill scripts run; "
             "explain_guard: Claude explains commands before asking; /explain",
    "tokens": "token accounting hooks, /token-review, token-analyst (needs logging)",
}
# Plain ASCII: redirected output on Windows uses the ANSI code page, where box characters fail.
BANNER = r"""     /\
   /    \    claude-guildhall
   | || |    installer
   \_||_/
"""
_LEGACY = re.compile(r"ai-log-[A-Za-z0-9_-]*\.ps1", re.IGNORECASE)
_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]+[^\\/]")
_SHORT_NAME = re.compile(r"~[0-9]")


class ArgError(Exception):
    pass


class Cancelled(Exception):
    pass


class CheckFailed(Exception):
    pass


class StepError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ArgError(message)


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog="install.py", description="Install, update or remove claude-guildhall in your user-level .claude folder.")
    p.add_argument("--dry-run", action="store_true", help="show the plan and change nothing")
    p.add_argument("--uninstall", action="store_true", help="remove what the install manifest lists")
    p.add_argument("--parts", help="comma-separated: " + ",".join(parts_mod.PART_NAMES))
    p.add_argument("--yes", action="store_true", help="do not ask; apply the plan")
    p.add_argument("--exclude", action="append", default=[], metavar="PATH",
                   help="client/NDA folder never to log (drive-letter path; repeatable)")
    p.add_argument("--no-exclude", action="store_true", help="there are no client/NDA folders")
    p.add_argument("--on-conflict", choices=("skip", "replace"),
                   help="what to do with files that are not ours (default: skip; replace backs them up)")
    p.add_argument("--skill-limits", choices=("yes", "no"),
                   help="with guard: turn off `!` shell lines in skills and commands, and ask before "
                        "`npx skills` (default: your last answer, else yes)")
    p.add_argument("--danger-band", choices=("yes", "no"),
                   help="with guard: show a red card above the prompt, in the desktop app only, while a "
                        "question marked DANGER waits (default: your last answer, else yes)")
    return p


def exclude_problem(path: str) -> str | None:
    """Same rules as `agent_stack_cli.py exclude add`, checked before anything is changed."""
    if not path or any(ch in path for ch in "\r\n\x00"):
        return "the folder is empty or contains a line break"
    if path[:2] in ("\\\\", "//", "\\/", "/\\"):
        return "device and UNC paths are not supported; use the drive-letter form, e.g. D:/work/client-a"
    if not _DRIVE_PATH.match(path):
        return "use an absolute drive-letter path, e.g. D:/work/client-a"
    if any(_SHORT_NAME.search(part) for part in re.split(r"[\\/]", path)):
        return "8.3 short paths are not supported; use the full folder name"
    absolute = os.path.abspath(path)
    if os.path.dirname(absolute) == absolute:
        return "a drive root is not a project folder"
    return None


def parse_args(argv: list[str]) -> argparse.Namespace:
    args = build_parser().parse_args(argv)
    if args.exclude and args.no_exclude:
        raise ArgError("--exclude and --no-exclude exclude each other")
    if args.uninstall and (args.parts is not None or args.exclude or args.no_exclude or args.on_conflict
                           or args.skill_limits or args.danger_band):
        raise ArgError("--uninstall takes only --dry-run and --yes")
    if args.parts is not None:
        names = {x.strip() for x in args.parts.split(",") if x.strip()}
        unknown = names - set(parts_mod.PART_NAMES)
        if unknown:
            raise ArgError(f"unknown part(s): {', '.join(sorted(unknown))}; known: {', '.join(parts_mod.PART_NAMES)}")
        args.parts = names
    for path in args.exclude:
        problem = exclude_problem(path)
        if problem:
            raise ArgError(f"--exclude: {problem}")
    return args


def in_venv() -> bool:
    return sys.prefix != sys.base_prefix


def claude_home() -> Path:
    return Path.home() / ".claude"


def make_tokens(claude: Path) -> dict[str, str]:
    return {
        "<PY>": Path(sys.executable).as_posix(),
        "<HOOKS_DIR>": (claude / "agent-stack" / "hooks").as_posix(),
        "<DELEGATION>": (claude / "agent-stack" / "DELEGATION.md").as_posix(),
        "<COMMANDS_DIR>": (claude / "commands").as_posix(),
    }


def _same_path(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def preflight() -> Path:
    if sys.platform != "win32":
        raise CheckFailed("this installer supports Windows only")
    if sys.version_info < (3, 12):
        raise CheckFailed("Python 3.12 or newer is required")
    if in_venv():
        raise CheckFailed("run it with the system Python, not from a virtual environment "
                          "(the hooks would depend on that environment)")
    claude = claude_home()
    if not claude.is_dir():
        raise CheckFailed(f"{claude} does not exist; start Claude Code once, then run this again")
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if config_dir and not _same_path(config_dir, claude):
        raise CheckFailed("CLAUDE_CONFIG_DIR points to another folder; the hooks always write to "
                          "~/.claude/agent-stack, so this setup is not supported")
    try:
        for value in make_tokens(claude).values():
            check_path(value)
    except UnsafePathError as exc:
        raise CheckFailed(f"{exc} (Python or the .claude folder)") from None
    if not Path(sys.executable).is_file():
        raise CheckFailed("cannot find the running python.exe")
    if Path(sys.executable).suffix.lower() != ".exe":
        raise CheckFailed("the running Python is not a .exe file; Claude Code starts the hooks directly, "
                          "without a shell, so their command must be a real python.exe")
    return claude


def run_cli(hooks_dir: Path, *args: str) -> tuple[int, str, str]:
    """Run the installed agent_stack_cli.py; `-X utf8` so non-ASCII paths print without errors."""
    script = hooks_dir / "agent_stack_cli.py"
    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(script), *args],
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            cwd=str(hooks_dir), timeout=60)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def _cli_ok(hooks_dir: Path, *args: str) -> str:
    code, stdout, stderr = run_cli(hooks_dir, *args)
    if code != 0:
        raise StepError(f"agent_stack_cli.py {' '.join(args[:2])} failed: {stderr or stdout or code}")
    return stdout


def find_on_path(name: str) -> str | None:
    """`name` + a PATHEXT suffix in an absolute PATH folder. Unlike shutil.which on Windows, the
    current folder is never searched, so a `claude.cmd` lying in it is not run."""
    exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e.strip()]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if not folder or not os.path.isabs(folder):
            continue
        for ext in exts:
            candidate = os.path.join(folder, name + ext.strip())
            if os.path.isfile(candidate):
                return candidate
    return None


def claude_version() -> tuple[int, int, int] | None:
    exe = find_on_path("claude")
    if not exe:
        return None
    try:
        result = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", result.stdout)
    return tuple(int(x) for x in match.groups()) if match else None


def legacy_hooks(settings: dict) -> list[str]:
    found = set()
    for groups in settings.get("hooks", {}).values():
        for group in groups:
            for hook in group.get("hooks", []):
                args = hook.get("args")
                text = " ".join([str(hook.get("command", ""))] + ([str(a) for a in args] if isinstance(args, list) else []))
                found.update(m.group(0) for m in _LEGACY.finditer(text))
    return sorted(found)


def _ask(input_fn, prompt: str) -> str:
    try:
        return input_fn(prompt)
    except (EOFError, KeyboardInterrupt):
        raise Cancelled from None


def ask_yes_no(input_fn, out, question: str, default: bool | None) -> bool:
    suffix = {True: " [Y/n] ", False: " [y/N] ", None: " [y/n] "}[default]
    while True:
        answer = _ask(input_fn, question + suffix).strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        if answer == "" and default is not None:
            return default
        out("Please answer y or n.")


def select_parts(args, manifest, input_fn, out) -> set[str]:
    previous = set(manifest.parts) if manifest else None
    if args.parts is not None:
        chosen = set(args.parts)
    elif args.yes:
        chosen = previous if previous is not None else {p for p, d in parts_mod.DEFAULTS.items() if d}
    else:
        out("Choose the parts to install (/guildhall is always installed):")
        chosen = set()
        for name in parts_mod.PART_NAMES:
            default = (name in previous) if previous is not None else parts_mod.DEFAULTS[name]
            if ask_yes_no(input_fn, out, f"  {name}: {DESCRIPTIONS[name]}?", default):
                chosen.add(name)
    resolved = parts_mod.resolve(chosen)
    if resolved != chosen:
        out("Note: tokens needs logging, so logging is added.")
    return resolved


def select_skill_limits(args, manifest, parts: set[str], input_fn, out) -> bool | None:
    """The answer to remember; without the guard part the earlier one is kept and nothing is applied."""
    previous = manifest.skill_limits if manifest else None
    if "guard" not in parts:
        if args.skill_limits:
            raise ArgError("--skill-limits needs the guard part")
        return previous
    if args.skill_limits:
        return args.skill_limits == "yes"
    default = True if previous is None else previous
    if args.yes or (args.dry_run and args.parts is not None):
        return default
    out("A skill or custom command can hold `!` lines: shell commands that run while it loads, with no prompt "
        "and no guard check. Yes turns them off in all your skills and commands, plugins included, and makes "
        "Claude Code ask before `npx skills`. The cost: your other skills and commands that use `!` lines stop "
        "running them. The stack's own files use none.")
    return ask_yes_no(input_fn, out, "Turn off `!` lines and ask before `npx skills`?", default)


def select_danger_band(args, manifest, parts: set[str], input_fn, out) -> bool | None:
    """The answer to remember, by the rules of `select_skill_limits`."""
    previous = manifest.danger_band if manifest else None
    if "guard" not in parts:
        if args.danger_band:
            raise ArgError("--danger-band needs the guard part")
        return previous
    if args.danger_band:
        return args.danger_band == "yes"
    default = True if previous is None else previous
    if args.yes or (args.dry_run and args.parts is not None):
        return default
    out("The danger card is a red card above the prompt while a guard question marked DANGER waits for your answer. "
        "Only the Claude desktop app shows it; the guard asks the same questions without it. Yes also adds the "
        f"card's folder to {st.PLUGIN_DIRS_KEY} under `env` in settings.json, so Claude Code loads its code in "
        "every session.")
    return ask_yes_no(input_fn, out, "Install the danger card?", default)


def danger_band_dir(claude: Path) -> str:
    return (claude / parts_mod.DANGER_BAND).as_posix()


def connect_problem(settings: dict, folder: str, foreign: list[str], owned: str | None) -> str | None:
    """Why the card's folder cannot be added to settings.json, None if it can. `foreign`: files kept in it
    that this installer did not write; `owned`: the entry an earlier run added."""
    if foreign and (owned or not st.lists_dir(st.plugin_dirs(settings), folder)):
        return (f"you keep files there that this installer did not write ({', '.join(foreign)}), and Claude Code "
                "would run their code in every session. To use the card, move them away or choose to replace them "
                "(--on-conflict replace, your copies are backed up) and run install.py again")
    if os.pathsep in folder:
        return f"its path contains `{os.pathsep}`, which separates the folders in {st.PLUGIN_DIRS_KEY}"
    # A terminal inside a session inherits the entry of settings.json, so the card's own folder is no obstacle.
    others = [e for e in os.environ.get(st.PLUGIN_DIRS_KEY, "").split(os.pathsep)
              if e.strip() and not st.lists_dir(e, folder)]
    if others and st.plugin_dirs(settings) is None:
        return (f"{st.PLUGIN_DIRS_KEY} is set in your environment but not in settings.json, and a value there "
                "could replace yours. Add the folder to your own variable, if it is not there yet")
    return None


def note_users_entry(before: dict, after: dict, folder: str, out) -> None:
    """The card's files go, but an entry the installer did not add stays and now names a missing folder."""
    try:
        in_settings = st.plugin_dirs(before) is not None
        value = st.plugin_dirs(after) if in_settings else os.environ.get(st.PLUGIN_DIRS_KEY)
    except st.SettingsError:
        return
    if st.lists_dir(value, folder):
        out(f"Note: {st.PLUGIN_DIRS_KEY} in {'settings.json' if in_settings else 'your environment'} lists {folder}. "
            "This installer did not add that entry and leaves it, but the folder's files are removed: "
            "delete the entry yourself.")


def _version_text(version) -> str:
    return ".".join(map(str, version)) if version else "unknown"


def on_failure_supported(version) -> bool:
    return version is not None and version >= MIN_CLAUDE_ON_FAILURE


def warn_fail_open(parts: set[str], version, out) -> None:
    if "guard" not in parts or on_failure_supported(version):
        return
    out(f"Warning: Claude Code version {_version_text(version)}: github_guard is installed without "
        f"`onFailure: block`, so it fails open: if the guard cannot start, crashes or times out, the command "
        f"or GitHub call goes through unchecked. Update Claude Code to {_version_text(MIN_CLAUDE_ON_FAILURE)} "
        "or newer and run install.py again to turn blocking on.")


def check_warnings(args, settings: dict, parts: set[str], input_fn, out, version=None) -> None:
    legacy = legacy_hooks(settings)
    if legacy:
        out(f"Warning: settings.json runs the older prompt-capture hooks {', '.join(legacy)}. They can copy "
            "your prompts into docs/ai-log.md of any repository with their marker. This installer does not "
            "remove them; see docs/install-common.md, Step 3.")
        if args.yes and not args.dry_run:
            raise CheckFailed("older prompt-capture hooks found; remove them first or run without --yes to confirm")
        if not args.dry_run and not ask_yes_no(input_fn, out, "Continue anyway?", False):
            raise Cancelled
    if not parts & parts_mod.HOOK_PARTS:
        return
    if version is not None and version < MIN_CLAUDE_HOOK_ARGS:
        message = (f"Claude Code {'.'.join(map(str, version))} is older than "
                   f"{'.'.join(map(str, MIN_CLAUDE_HOOK_ARGS))}, which added the hook option `args`; it would "
                   "start python.exe without the hook script, so no hook of logging, guard or tokens would work. "
                   "Update Claude Code first")
        if args.dry_run:
            out(f"Warning: {message}. A real install stops here.")
            return
        raise CheckFailed(message)
    if parts & parts_mod.ANALYST_PARTS:
        floor = ".".join(map(str, MIN_CLAUDE))
        if version is None:
            out(f"Warning: could not determine the Claude Code version. The analysts' read barrier needs {floor} "
                "or newer; on the first /retro-review or /token-review run the check must print `Barrier: ok`.")
        elif version < MIN_CLAUDE:
            out(f"Warning: Claude Code {'.'.join(map(str, version))} is older than {floor}; the read barrier of "
                "retro-analyst and token-analyst may not apply. Update Claude Code first.")
            if args.yes and not args.dry_run:
                raise CheckFailed(f"Claude Code older than {floor}; update it or run without --yes to confirm")
            if not args.dry_run and not ask_yes_no(input_fn, out, "Install the analysts anyway?", False):
                raise Cancelled


def data_dir_override(settings: dict) -> str | None:
    """AGENT_STACK_DATA as the hooks may see it: settings.json `env` first, then this process."""
    env = settings.get("env")
    value = env.get("AGENT_STACK_DATA") if isinstance(env, dict) else None
    if value is None:
        value = os.environ.get("AGENT_STACK_DATA")
    return str(value) if value else None


def _common_module():
    """agent_stack_common.py of this repository (the copy the hooks will run), loaded by path."""
    path = REPO / "common" / "hooks" / "agent_stack_common.py"
    spec = importlib.util.spec_from_file_location("guildhall_agent_stack_common", path)
    if spec is None or spec.loader is None:
        raise CheckFailed("cannot load common/hooks/agent_stack_common.py")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except (OSError, SyntaxError) as exc:
        raise CheckFailed(f"cannot load common/hooks/agent_stack_common.py ({type(exc).__name__})") from None
    return module


def override_honoured(override: str, claude: Path) -> bool:
    """Whether the hooks would use this AGENT_STACK_DATA. Their check against a session's cwd
    depends on the project and is left out."""
    path = Path(override).expanduser()
    return path.is_absolute() and _common_module().override_allowed(path, claude / "agent-stack")


def check_data_dir(args, settings: dict, logging_new: bool, excludes: list[str], out,
                   claude: Path | None = None) -> None:
    """Refuse when the hooks honour an AGENT_STACK_DATA: they would read another folder than the one
    the exclusions go to. An ignored override is only noted."""
    override = data_dir_override(settings)
    if not override or not (logging_new or excludes):
        return
    claude = claude if claude is not None else claude_home()
    if not override_honoured(override, claude):
        out(f"Note: AGENT_STACK_DATA is set but ignored by the hooks (not an absolute path listed in "
            f"{claude / 'agent-stack' / 'data-dir.txt'}); logging uses {claude / 'agent-stack'}.")
        return
    message = (f"AGENT_STACK_DATA is set ({override}) and listed in data-dir.txt: the logging hooks keep "
               "their data and read the exclude list there, while this installer writes to "
               "~/.claude/agent-stack. Remove AGENT_STACK_DATA (settings.json `env` and your environment) "
               "or its line in data-dir.txt and run this again, or install logging by hand "
               "(docs/install-common.md)")
    if args.dry_run:
        out(f"Warning: {message}.")
        return
    raise CheckFailed(message)


def ask_exclusions(args, input_fn, out) -> list[str]:
    if args.exclude:
        return list(args.exclude)
    if args.no_exclude:
        return []
    if args.yes:
        raise ArgError("--yes with logging needs --exclude PATH (repeatable) or --no-exclude")
    out("Logging records your prompts for every project unless its folder is excluded. Client and NDA "
        "folders are excluded before the hooks are connected.")
    if not ask_yes_no(input_fn, out, "Do you have client or NDA project folders that must not be logged?", None):
        return []
    paths: list[str] = []
    while True:
        answer = _ask(input_fn, "  Folder to exclude (e.g. D:/work/client-a; empty line to finish): ").strip()
        if len(answer) > 1 and answer[0] == answer[-1] and answer[0] in "\"'":
            answer = answer[1:-1]
        if not answer:
            return paths
        problem = exclude_problem(answer)
        if problem:
            out(f"  Not added: {problem}.")
            continue
        paths.append(answer)


def _hook_line(h: st.HookEntry) -> str:
    matcher = f" [{h.matcher}]" if h.matcher else ""
    return f"  {h.event}{matcher}: {h.shown()}"


def show_plan(out, claude: Path, parts: set[str], p: plan_mod.Plan, stale, added, already, upgraded, excludes,
              logging_new, failure_added=(), failure_kept=(), limits: st.SkillLimits | None = None) -> None:
    out(f"Claude folder: {claude}")
    out(f"Parts: {', '.join(sorted(parts)) or '(none)'} + /guildhall")
    for label, items in (("create", p.create), ("update", p.update), ("remove", p.remove)):
        if items:
            out(f"Files to {label} ({len(items)}):")
            out("\n".join(f"  {a.dest}" for a in items))
    if p.unchanged:
        out(f"Files already up to date: {len(p.unchanged)}")
    if p.conflict:
        out(f"Conflicts ({len(p.conflict)}): kept unless you choose replace (your copy then goes to "
            "agent-stack/backup/<time>/):")
        out("\n".join(f"  {a.dest} ({a.reason})" for a in p.conflict))
    if p.kept:
        out("Kept, edited after install (their part is no longer selected):")
        out("\n".join(f"  {a.dest}" for a in p.kept))
    if stale:
        out(f"settings.json: remove {len(stale)} hook entr{'y' if len(stale) == 1 else 'ies'}:")
        out("\n".join(_hook_line(h) for h in stale))
    if added:
        out(f"settings.json: add {len(added)} hook entr{'y' if len(added) == 1 else 'ies'}:")
        out("\n".join(_hook_line(h) for h in added))
    if upgraded:
        out(f"settings.json: switch {len(upgraded)} hook entr{'y' if len(upgraded) == 1 else 'ies'} of an older "
            "install from shell form to exec form (command + args), in place:")
        out("\n".join(_hook_line(h) for h in upgraded))
    if already:
        out(f"settings.json: {len(already)} hook entr{'y' if len(already) == 1 else 'ies'} already connected")
    if failure_added:
        out(f"settings.json: add `onFailure` to {len(failure_added)} connected hook "
            f"entr{'y' if len(failure_added) == 1 else 'ies'} (the guard then blocks the call when it cannot run):")
        out("\n".join(f"{_hook_line(h)}  -> onFailure: {h.on_failure}" for h in failure_added))
    for h, value in failure_kept:
        out(f"settings.json: kept your own onFailure value {json.dumps(value)} (this installer would set "
            f"{json.dumps(h.on_failure)}); not changed:\n{_hook_line(h)}")
    if limits:
        for verb, items in (("remove", limits.removed), ("add", limits.added)):
            if items:
                out(f"settings.json: {verb} {len(items)} skill setting{'' if len(items) == 1 else 's'}:")
                out("\n".join(f"  {x}" for x in items))
        if limits.kept is not None:
            out(f"settings.json: kept your own {st.SKILL_SHELL_KEY} value {json.dumps(limits.kept)}: `!` lines in "
                "skills and commands still run")
    if "logging" in parts:
        if excludes:
            out("Folders to exclude from logging (written before the hooks are connected):")
            out("\n".join(f"  {x}" for x in excludes))
        elif logging_new:
            out("No client or NDA folders to exclude.")


def show_band(out, band: st.PluginDir) -> None:
    for verb, items in (("remove from", band.removed), ("add to", band.added)):
        if items:
            out(f"settings.json: {verb} env.{st.PLUGIN_DIRS_KEY} (the danger card):")
            out("\n".join(f"  {x}" for x in items))


def _owned(h: st.HookEntry, claude: Path, files: dict[str, str]) -> bool:
    """An already-present hook counts as ours if it runs a script this manifest installed."""
    script = st.script_path(h.words())
    prefix = st.norm_path((claude / "agent-stack" / "hooks").as_posix()) + "/"
    if not script or not script.startswith(prefix):
        return False
    rel = "agent-stack/hooks/" + script[len(prefix):]
    return any(dest.casefold() == rel for dest in files)


def run_hook(command: str, args, payload: dict, timeout: int, cwd: str) -> tuple[int, str, str]:
    """Run one exec-form hook as Claude Code does (argument list, no shell, JSON on stdin)."""
    result = subprocess.run([command, *args], input=json.dumps(payload).encode("utf-8"), capture_output=True,
                            timeout=timeout, cwd=cwd, shell=False)
    return (result.returncode, result.stdout.decode("utf-8", "replace"),
            result.stderr.decode("utf-8", "replace"))


def check_guard(settings: dict, desired: list[st.HookEntry], claude: Path) -> None:
    """Run each github_guard command exactly as `settings` will hold it, with a harmless input.
    Anything but exit 0 and no output raises StepError: a broken blocking guard blocks every command."""
    seen = set()
    for entry in desired:
        if st.script_name(entry.words()) != GUARD_SCRIPT:
            continue
        for hook in st.matching_hooks(settings, entry):
            words = st.hook_words(hook.get("command"), hook.get("args"))
            if not words or "args" not in hook:
                continue
            key = tuple(words)
            if key in seen:
                continue
            seen.add(key)
            timeout = hook.get("timeout", entry.timeout)
            timeout = timeout if isinstance(timeout, int) and not isinstance(timeout, bool) and timeout > 0 else 10
            probe = dict(GUARD_PROBE, cwd=str(claude))
            try:
                code, stdout, stderr = run_hook(words[0], words[1:], probe, timeout, str(claude))
            except (OSError, subprocess.SubprocessError) as exc:
                raise StepError(f"github_guard self-check: the hook did not run ({type(exc).__name__}); "
                                "no hook was connected") from None
            if code != 0 or stdout.strip() or stderr.strip():
                detail = (stderr.strip() or stdout.strip())[:200]
                raise StepError(f"github_guard self-check failed (exit code {code}"
                                f"{'; ' + detail if detail else ''}); no hook was connected")


def _restore_settings(path: Path, original: bytes | None) -> None:
    if original is None:
        path.unlink(missing_ok=True)
    else:
        st.write_bytes_atomic(path, original)


def execute(claude, settings_path, p, parts, previous_parts, on_conflict, stale, desired, excludes, out,
            limits_answer=None, limits_wanted=None, band_answer=None, band_wanted=None) -> int:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    original = settings_path.read_bytes() if settings_path.exists() else None
    saved = st.backup(settings_path, stamp) if original is not None else None
    hooks_dir = claude / "agent-stack" / "hooks"
    journal = None
    setup_before = None
    added_excludes: list[str] = []
    try:
        if stale:  # hooks of dropped parts go first, so none points at a file removed below
            st.write_atomic(settings_path, st.remove(st.load(settings_path), stale))
        new_manifest, journal = plan_mod.apply_with_journal(p, claude, on_conflict, stamp)
        if (hooks_dir / "agent_stack_cli.py").is_file():
            setup_before = _cli_ok(hooks_dir, "setup", "status")
            if "logging" in parts:
                if "logging" not in previous_parts:
                    _cli_ok(hooks_dir, "setup", "reset")  # first-run question open until answered below
                for folder in excludes:
                    if _cli_ok(hooks_dir, "exclude", "add", folder).startswith("added:"):
                        added_excludes.append(folder)
            _cli_ok(hooks_dir, "setup", "done")
        loaded = st.load(settings_path)
        merged, added, already, upgraded = st.merge(loaded, desired)
        merged = st.apply_on_failure(merged, desired)[0]
        owned = p.previous.settings if p.previous else {}
        limits = st.apply_skill_limits(merged, limits_wanted or {}, owned)
        band = st.apply_plugin_dir(limits.settings, band_wanted, owned.get("plugin_dir"))
        merged = band.settings
        new_manifest.skill_limits, new_manifest.settings = limits_answer, limits.owned
        new_manifest.danger_band = band_answer
        if band.owned:
            new_manifest.settings["plugin_dir"] = band.owned
        check_guard(merged, desired, claude)  # before anything is connected
        if merged != loaded:
            st.write_atomic(settings_path, merged)  # hooks only after the exclusions
        new_manifest.hooks = [h.to_dict() for h in added + [h for h in upgraded + already
                                                             if _owned(h, claude, new_manifest.files)]]
        journal.touch(mf.manifest_path(claude))
        mf.save(claude, new_manifest)
    except BaseException as exc:
        problems = []
        if setup_before in ("done", "pending"):
            try:
                run_cli(hooks_dir, "setup", "done" if setup_before == "done" else "reset")
            except (OSError, subprocess.SubprocessError):
                problems.append("first-run flag")
        if journal is not None:
            problems += journal.rollback()
        try:
            _restore_settings(settings_path, original)
        except OSError:
            problems.append(str(settings_path))
        reason = "cancelled" if isinstance(exc, KeyboardInterrupt) else f"{type(exc).__name__}: {exc}"
        out(f"Error ({reason}). Everything installed in this run was rolled back.")
        if saved:
            out(f"settings.json backup: {saved}")
        if added_excludes:
            out("Kept on purpose: the exclusions added in this run (" + ", ".join(added_excludes) + ").")
        if problems:
            out("Could not restore: " + ", ".join(problems))
        return EXIT_CANCEL if isinstance(exc, KeyboardInterrupt) else EXIT_FAIL

    try:
        st.load(settings_path)
    except st.SettingsError as exc:
        out(f"Warning: settings.json does not read back cleanly ({exc}); restore it from {saved}.")
        return EXIT_FAIL
    if (hooks_dir / "agent_stack_cli.py").is_file():
        code, stdout, stderr = run_cli(hooks_dir, "status")
        out(stdout if code == 0 else f"Warning: status check failed: {stderr}")
    out("Done. Restart Claude Code so it loads the new agents, commands and hooks. Run /guildhall for an overview.")
    if saved:
        out(f"settings.json backup: {saved}")
    skipped = [a.dest for a in p.conflict] if on_conflict == "skip" else []
    if skipped:
        out("Not installed (conflicts kept): " + ", ".join(skipped))
    out(f"Optional: paste {REPO / 'common' / 'CLAUDE.snippet.md'} into your CLAUDE.md yourself; "
        "the installer never edits CLAUDE.md.")
    if parts & parts_mod.AGENT_PARTS:
        out(f"Optional, with the superpowers plugin: paste the \"Work with superpowers\" block from "
            f"{REPO / 'common' / 'CLAUDE.optional.md'} the same way.")
    return EXIT_OK


def uninstall_flow(args, claude, settings_path, current, manifest, input_fn, out) -> int:
    if manifest is None:
        out("No install manifest found: nothing was installed by this installer, so nothing is removed. "
            "A manual install is removed by hand (docs/install-common.md, Rollback).")
        return EXIT_FAIL
    entries = manifest.hook_entries()
    without_hooks = st.remove(current, entries)
    limits = st.apply_skill_limits(without_hooks, {}, manifest.settings)
    try:
        band = st.apply_plugin_dir(limits.settings, None, manifest.settings.get("plugin_dir"))
    except st.SettingsError as exc:
        raise CheckFailed(f"{exc}; fix it first") from None
    new_settings = band.settings
    settings_change = new_settings != current
    out(f"Claude folder: {claude}")
    out(f"Files to remove ({len(manifest.files)}; files edited after install are kept):")
    out("\n".join(f"  {d}" for d in sorted(manifest.files)))
    if manifest.backups:
        out("Your earlier copies to put back: " + ", ".join(sorted(manifest.backups)))
    if without_hooks != current:
        out(f"settings.json: remove {len(entries)} hook entries:")
        out("\n".join(_hook_line(h) for h in entries))
    if limits.removed:
        out("settings.json: remove the skill settings this installer added:")
        out("\n".join(f"  {x}" for x in limits.removed))
    show_band(out, band)
    if any(d.startswith(parts_mod.DANGER_BAND + "/") for d in manifest.files):
        note_users_entry(current, new_settings, danger_band_dir(claude), out)
    out(f"Kept: logs, reports and settings of the data folder {claude / 'agent-stack'}.")
    if args.dry_run:
        out("Dry run: nothing was changed.")
        return EXIT_OK
    if not args.yes and _ask(input_fn, "Type yes to uninstall: ").strip().lower() != "yes":
        raise Cancelled
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    original = settings_path.read_bytes() if settings_path.exists() else None
    saved = st.backup(settings_path, stamp) if original is not None and settings_change else None
    try:
        if settings_change:  # hooks first: none may point at a removed script
            st.write_atomic(settings_path, new_settings)
        report = plan_mod.uninstall(claude, manifest)
    except BaseException as exc:
        try:
            _restore_settings(settings_path, original)
        except OSError:
            out(f"Could not restore settings.json; backup: {saved}")
        out(f"Error ({type(exc).__name__}: {exc}). Nothing was removed.")
        return EXIT_CANCEL if isinstance(exc, KeyboardInterrupt) else EXIT_FAIL
    try:
        mf.manifest_path(claude).unlink(missing_ok=True)
    except OSError as exc:
        out(f"Warning: could not delete the manifest ({type(exc).__name__}).")
    out(f"Removed {len(report.removed)} files.")
    if report.restored:
        out("Put back your earlier copies: " + ", ".join(report.restored))
    if report.kept_modified:
        out("Kept (edited after install): " + ", ".join(report.kept_modified))
    out(f"Not removed: logs, reports and the exclude list in {claude / 'agent-stack'} (ai-log, worklog, state, "
        "reports, retro, usage). Delete that folder yourself if you no longer want them; it cannot be undone.")
    if saved:
        out(f"settings.json backup: {saved}")
    out("If you pasted a block from CLAUDE.snippet.md or CLAUDE.optional.md into a CLAUDE.md, remove it by hand.")
    out("Restart every open Claude Code session now: a session started before the uninstall may still run "
        "the removed hooks, and a github_guard entry with onFailure: block then blocks every command. If "
        "commands are blocked anyway, see docs/install-common.md, Rollback (edit settings.json by hand).")
    return EXIT_OK


def run(args, input_fn, out) -> int:
    out(BANNER)
    claude = preflight()
    settings_path = claude / "settings.json"
    if st.is_link(settings_path):
        raise CheckFailed("settings.json is a symlink or junction; this installer will not replace it")
    try:
        current = st.load(settings_path)
        manifest = mf.load(claude)
    except (st.SettingsError, mf.ManifestError) as exc:
        raise CheckFailed(f"{exc}; fix or restore it first") from None
    if args.uninstall:
        return uninstall_flow(args, claude, settings_path, current, manifest, input_fn, out)

    try:
        example = json.loads((REPO / "common" / "settings.example.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CheckFailed(f"cannot read common/settings.example.json ({type(exc).__name__})") from None
    tokens = make_tokens(claude)
    parts = select_parts(args, manifest, input_fn, out)
    version = claude_version() if parts & parts_mod.HOOK_PARTS else None
    check_warnings(args, current, parts, input_fn, out, version)
    previous_parts = set(manifest.parts) if manifest else set()
    logging_new = "logging" in parts and "logging" not in previous_parts
    if "logging" in parts and not args.dry_run:
        excludes = ask_exclusions(args, input_fn, out)
    else:
        excludes = list(args.exclude)
    if "logging" in parts:
        check_data_dir(args, current, logging_new, excludes, out, claude)
    limits_answer = select_skill_limits(args, manifest, parts, input_fn, out)
    band_answer = select_danger_band(args, manifest, parts, input_fn, out)
    band_on = bool(band_answer) and "guard" in parts
    band_dir = danger_band_dir(claude)

    try:
        p = plan_mod.build_plan(REPO, claude, parts, manifest, tokens, band_on)
        desired = st.hooks_from_example(example, parts, tokens, on_failure=on_failure_supported(version))
        stale = st.stale_entries(manifest.hook_entries() if manifest else [], desired)
        preview, added, already, upgraded = st.merge(st.remove(current, stale), desired)
        preview, failure_added, failure_kept = st.apply_on_failure(preview, desired)
        limits_wanted = st.skill_limits_from_example(example) if limits_answer and "guard" in parts else {}
        owned = manifest.settings if manifest else {}
        limits = st.apply_skill_limits(preview, limits_wanted, owned)
    except (plan_mod.PlanError, st.SettingsError, mf.ManifestError) as exc:
        raise CheckFailed(str(exc)) from None
    show_plan(out, claude, parts, p, stale, added, already, upgraded, excludes, logging_new,
              failure_added, failure_kept, limits)
    warn_fail_open(parts, version, out)

    on_conflict = args.on_conflict
    if on_conflict is None:
        if p.conflict and not args.yes and not args.dry_run:
            replace = ask_yes_no(input_fn, out, "Replace the conflicting files (your copies are backed up)?", False)
            on_conflict = "replace" if replace else "skip"
        else:
            on_conflict = "skip"
    prefix = parts_mod.DANGER_BAND + "/"
    foreign = [a.dest.removeprefix(prefix) for a in p.conflict if on_conflict == "skip"
               and a.dest.startswith(prefix) and not (manifest and a.dest in manifest.files)]
    try:
        band_problem = connect_problem(current, band_dir, foreign, owned.get("plugin_dir")) if band_on else None
        band_wanted = band_dir if band_on and not band_problem else None
        band = st.apply_plugin_dir(limits.settings, band_wanted, owned.get("plugin_dir"))
    except st.SettingsError as exc:
        raise CheckFailed(str(exc)) from None
    show_band(out, band)
    if band_problem:
        out(f"Note: the danger card is not connected in settings.json: {band_problem}. Folder: {band_dir}")
    if any(a.dest.startswith(prefix) for a in p.remove):
        note_users_entry(current, band.settings, band_dir, out)
    changes = (p.create or p.update or p.remove or (p.conflict and on_conflict == "replace") or stale or added
               or upgraded or failure_added or excludes or manifest is None or set(manifest.parts) != parts
               or limits.added or limits.removed or limits_answer != manifest.skill_limits
               or band.added or band.removed or band_answer != manifest.danger_band)
    if not changes:
        out("Nothing to change.")
        return EXIT_OK
    if args.dry_run:
        out("Dry run: nothing was changed.")
        return EXIT_OK
    if not args.yes and _ask(input_fn, "Type yes to apply these changes: ").strip().lower() != "yes":
        raise Cancelled
    return execute(claude, settings_path, p, parts, previous_parts, on_conflict, stale, desired, excludes, out,
                   limits_answer, limits_wanted, band_answer, band_wanted)


def main(argv: list[str], input_fn=input, out=print) -> int:
    try:
        args = parse_args(argv)
    except ArgError as exc:
        out(f"install.py: {exc}")
        return EXIT_ARGS
    except SystemExit as exc:  # --help
        return EXIT_OK if not exc.code else EXIT_ARGS
    try:
        return run(args, input_fn, out)
    except ArgError as exc:
        out(f"install.py: {exc}. Nothing was changed.")
        return EXIT_ARGS
    except Cancelled:
        out("Cancelled. Nothing was changed.")
        return EXIT_CANCEL
    except CheckFailed as exc:
        out(f"Stopped: {exc}. Nothing was changed.")
        return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
