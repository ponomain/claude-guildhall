"""Claude Code PreToolUse guard: asks before a file in a skill folder runs or a skill is installed.

Reads the PreToolUse JSON on stdin. Prints a hookSpecificOutput "ask" on stdout, or nothing.
Always exits 0. Stdlib only; no network; writes no files. Limits: docs/hook-schema.md.
"""
import importlib.util
import json
import re
import sys
from pathlib import Path

# Leftmost match decides, so a plugin's own `skills` folder is silent, but a `.claude/plugins`
# folder planted inside a skill is not.
SKILL_DIR = re.compile(r"(?:^|/)\.(?:claude/(plugins)|(?:claude|agents|cursor|codex|opencode)/skills)(?:/|$)")
PWD = re.compile(r"^\$(?:pwd|\{pwd\})(?=[\\/]|$)", re.I)
PROGRAM_EXT = re.compile(r"\.(?:bat|cmd|com|exe|ps1|sh|pyw?|[cm]?[jt]s|go)$", re.I)
PYTHON = re.compile(r"(?:py|pyw|pythonw?|pypy)[\d.]*")
INTERPRETER = re.compile(r"(?:py|pyw|pythonw?|pypy|node|nodejs|tsx|ts-node|perl|ruby|php|lua|java|dotnet|"
                         r"wscript|cscript|mshta|rundll32|bash|sh|zsh|dash|ksh|git-bash|powershell|pwsh)[\d.]*"
                         r"|\.|source|invoke-item|ii|import-module|ipmo|[$%].+")
EVALUATORS = {"iex", "invoke-expression"}
RUNNERS = {"npx", "npm", "pnpm", "pnpx", "yarn", "bun", "bunx", "deno", "uv", "uvx", "go", "corepack"}
SUBCOMMANDS = {"run", "exec", "x", "dlx"}
# Options that take no value. After any other option the next word may be its value or the program
# file, so both are checked.
FLAG = re.compile(r"--|-[ABEIOSbdilnqsuvxy]+|-\d[\d.-]*|--[\w-]+=.*|--(?:yes|quiet|silent|no-.*|allow-.*)"
                  r"|//.*")
PS_OPERATOR = re.compile(r"-[ci]?(?:not)?(?:eq|ne|like|match|contains|in|replace|split|join|is|as|and|or|f)", re.I)
# Options that load a file before the program; with a space, program_words() already sees the value.
LOADER = re.compile(r"--(?:import|require|(?:experimental-)?loader|init-file|rcfile)=(.+)")
PS_JOBS = {"start-job", "sajb", "start-threadjob", "invoke-command", "icm"}
SKILLS_CLI = re.compile(r"(?:npm:)?(skills|add-skill)(?:@.*)?")
# Padding a command must end in a prompt, not in a timeout that lets the call through.
MAX_CANDIDATES = 50
MAX_WORDS = 300_000
DANGER = "\U0001f534 DANGER: "  # as in github_guard, which may be missing here
INSTALL = {"add", "a", "install", "i", "experimental_install"}


class CommandTooLongToInspect(Exception):
    """The class name is what the user sees in the prompt."""


def load_github_guard():
    """A private copy of the module: its hooks are replaced below without affecting other importers."""
    sys.dont_write_bytecode = True
    path = Path(__file__).resolve().parent / "github_guard" / "github_guard.py"
    spec = importlib.util.spec_from_file_location("_skill_guard_parser", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def program_words(name, args):
    """Suffixes of `args` that may start with the program file; [] = read from stdin, None = inline code."""
    found, after_option = [], False
    for i, a in enumerate(args):
        low = a.lower()
        if not a.startswith(("-", "//")):
            found.append(args[i:])
            if len(found) > MAX_CANDIDATES:
                raise CommandTooLongToInspect()
            if not after_option:
                break
            after_option = False
        elif name in ("powershell", "pwsh"):
            if len(a) > 1 and "-file".startswith(low):
                return [args[i + 1:]] if args[i + 1:] else []
            if len(a) > 1 and ("-command".startswith(low) or "-encodedcommand".startswith(low)):
                return found or None
            after_option = not re.fullmatch(r"-no\w+|-[ms]ta|-l(?:ogin)?", low)
        elif name[:1] in "$%" and PS_OPERATOR.fullmatch(a):
            return None
        elif PYTHON.fullmatch(name) and a == "-m":
            return found + [["."]]  # modules are looked up in the current folder first
        elif re.fullmatch(r"-[A-Za-z]*c", a) or (not PYTHON.fullmatch(name) and not name.endswith("sh")
                                                 and low in ("-e", "-p", "-pe", "--eval", "--print")):
            return found or None
        else:
            after_option = not FLAG.fullmatch(a)
    return found


def installs_skill(gg, name, words):
    if name not in RUNNERS and not SKILLS_CLI.fullmatch(name):
        return False
    cli = None
    for word in words:
        if not word.startswith("-"):
            if cli and (word.lower() in INSTALL or cli[1] == "add-skill"):
                return True
            cli = SKILLS_CLI.fullmatch(gg.norm_name(word))
    return False


def connect(gg):
    """Make github_guard's shell walk (wrappers, nested shells, `cd`) report to this guard's checks."""
    resolve = gg.norm_path

    class Ctx(gg.Ctx):
        def __init__(self, cwd):
            super().__init__(cwd)
            self.seen, self.work = set(), 0

        def add(self, decision, reason):
            if "EncodedCommand" in reason or "too deep" in reason:  # its other findings are about GitHub and deletes
                self.ask(reason)

        def ask(self, reason):
            self.findings.append(("ask", reason[:300]))

        def in_skill(self, word):
            m = SKILL_DIR.search(gg.norm_path(word, self.cwd) or "")
            return bool(m and not m[1])

    def norm_path(raw, cwd):
        """Keeps an unknown variable as text, so `$ROOT/.claude/skills/x` is still recognised."""
        raw = PWD.sub(".", raw.strip())
        return resolve(raw, cwd) or (gg._np(raw) if raw else None)

    def check_script(text, dialect, ctx, depth):
        out = []
        try:
            gg.Parser(text, dialect, out, depth).parse(0, None)
        except (gg.ParseError, gg.DepthError) as e:
            if "skill" in text.lower() or ctx.in_skill("."):
                ctx.ask("command mentions skills but could not be parsed (%s)" % (e or "nested too deep"))
            return
        for k, c in enumerate(out):
            if c.dialect == "ps" and len(c.words) == 3 and c.words[1] == "=" and not PROGRAM_EXT.search(c.words[2]):
                continue  # `$dir = "...\skills\x"`: the parser drops the quotes, so it looks like a call
            gg.analyze(c.words, c.redirs, c.dialect, ctx, depth)
            if c.sep == "|" and k + 1 < len(out) and out[k + 1].words:
                check_stdin(out[k + 1].words, c.words[1:], ctx)

    def check_stdin(words, sources, ctx):
        name, args = gg.norm_name(words[0]), words[1:]
        reads = not args if name in EVALUATORS else INTERPRETER.fullmatch(name) and (
            "-s" in args or program_words(name, args) == [])
        source = next((s for s in sources if ctx.in_skill(s)), None) if reads else None
        if source:
            ctx.ask("feeds a file from a skill folder to %s: %s" % (name, source))

    def visit(words, redirs, ctx):
        if not words or (ctx.cwd, tuple(words)) in ctx.seen:
            return
        ctx.seen.add((ctx.cwd, tuple(words)))
        ctx.work += len(words)
        if ctx.work > MAX_WORDS:
            raise CommandTooLongToInspect()
        first, args, name = words[0], words[1:], gg.norm_name(words[0])
        if installs_skill(gg, name, words):
            ctx.ask("installs a skill, which can bring scripts with it: " + " ".join(words))
        programs = []
        if re.search(r"[\\/]", first) or PROGRAM_EXT.search(first):
            programs.append(first)
        if name in RUNNERS:
            for flag, value in zip(args, args[1:]):
                if flag in ("-c", "--call"):
                    gg.check_script(value, "bash", ctx, 1)
            for rest in program_words(name, args[1:] if args and args[0] in SUBCOMMANDS else args) or []:
                gg.analyze(rest, redirs, "bash", ctx, 1)
        elif INTERPRETER.fullmatch(name):
            programs += [p[0].split(",")[0] for p in program_words(name, args) or []]
            if not PYTHON.fullmatch(name):
                programs += [m[1] for m in map(LOADER.fullmatch, args) if m]
            check_stdin(words, redirs, ctx)
        elif name in PS_JOBS:
            for prev, a in zip([""] + args, args):
                option, _, value = a.partition(":")
                if gg.is_prefix(option.lower(), "-filepath", 2) and value:
                    programs.append(value)
                elif gg.is_prefix(prev.lower(), "-filepath", 2) or a.lower().endswith(".ps1") and prev[:1] != "-":
                    programs.append(a)
        program = next((p for p in programs if ctx.in_skill(p)), None)
        if program:
            where = " (current folder: %s)" % ctx.cwd if not SKILL_DIR.search(gg._np(program)) else ""
            ctx.ask("runs a file from a skill folder: %s%s" % (program, where))

    gg.Ctx, gg.norm_path, gg.check_script, gg._sensitive, gg.emit = Ctx, norm_path, check_script, visit, emit
    gg._risks = lambda *_: None  # github_guard asks about those itself
    return gg


def emit(decision, reason):
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                  "permissionDecisionReason": DANGER + "Skill guard: " + reason.removeprefix(DANGER)}}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))
    sys.stdout.flush()


def main():
    try:
        return connect(load_github_guard()).main()
    except Exception as e:  # fail to a prompt: never crash, never silently allow
        emit("ask", "guard error (%s)" % type(e).__name__)
        return 0


if __name__ == "__main__":
    sys.exit(main())
