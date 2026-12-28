"""Claude Code PreToolUse guard: GitHub writes, destructive or risky commands, changes to the stack's own files.

Reads the PreToolUse JSON on stdin. Prints a hookSpecificOutput decision
("ask" or "deny") on stdout, or nothing for "allow". Always exits 0.
Stdlib only; no network; writes no files.
"""

import base64
import fnmatch
import json
import os
import posixpath
import re
import shlex
import sys

MAX_DEPTH = 8
MAX_STDIN = 2 * 1024 * 1024
MAX_COMMAND = 300_000
MAX_WRAPPERS = 30
MAX_CWD = 1024
MAX_WORK = 4_000_000  # characters of paths and variable values resolved per call, well under 1 s of work

GUARD_DIR = os.path.dirname(os.path.abspath(__file__))
HOOKS_DIR = os.path.dirname(GUARD_DIR)
HOME = os.path.expanduser("~")
# Optional extra roots that recursive deletes must never target, in addition to
# the drive roots, the user home and ~/.claude, e.g. [r"<WORKSPACE_ROOT>"].
EXTRA_PROTECTED = []

DENY_SUFFIX = "; hard-blocked, run it yourself in a terminal if intended"
DANGER = "\U0001f534 DANGER: "  # marks questions about irreversible actions and weaker protection


class ParseError(Exception):
    pass


class DepthError(Exception):
    pass


# Shell-ish parser for bash, PowerShell and cmd. Produces simple commands.

class ReadTarget(str):
    """File after `<`: the command reads it."""


class Mention(str):
    """An argument that is text or an exclusion: a path in it is not a file the command changes."""


class Cmd:
    __slots__ = ("words", "redirs", "sep", "dialect")

    def __init__(self, words, redirs, sep, dialect):
        self.words, self.redirs, self.sep, self.dialect = words, redirs, sep, dialect


SHELLS_BASH = {"bash", "sh", "zsh", "dash", "ksh", "git-bash"}
SHELLS_PS = {"powershell", "pwsh", "powershell_ise"}
STDIN_SHELLS = SHELLS_BASH | SHELLS_PS | {"cmd", "iex", "invoke-expression"}
ECHO_LIKE = {"echo", "printf", "write-output", "write", "write-host"}


class Parser:
    # Bash drops `\` before a letter, but unquoted Windows paths are only recognised with it: decide() tries both.
    # Class attributes, so that the parsers of nested shells and skill_guard follow the same reading.
    drops_backslash = False
    kept_backslash = False  # set when a parser kept one, so the other reading can differ

    def __init__(self, text, dialect, out, depth):
        if depth > MAX_DEPTH:
            raise DepthError()
        self.s, self.n, self.d, self.out, self.depth = text, len(text), dialect, out, depth
        self.notes = []  # reasons to ask found during parsing

    def sub(self, text, dialect):
        p = Parser(text, dialect, self.out, self.depth + 1)
        p.parse(0, None)
        self.notes.extend(p.notes)

    def parse(self, i, closer):
        s, n, d = self.s, self.n, self.d
        local = []
        st = {"words": [], "redirs": [], "cur": None, "rp": False}
        heredocs = []
        line_start = 0

        def end_word():
            if st["cur"] is not None:
                w = "".join(st["cur"])
                (st["redirs"] if st["rp"] else st["words"]).append(ReadTarget(w) if st["rp"] == "<" else w)
                st["rp"] = False
                st["cur"] = None

        def end_cmd(sep):
            end_word()
            if st["words"] or st["redirs"]:
                c = Cmd(st["words"], st["redirs"], sep, d)
                local.append(c)
                self.out.append(c)
            elif sep and local and local[-1].sep in ("", None):
                local[-1].sep = sep
            st["words"], st["redirs"], st["rp"] = [], [], False

        def app(ch):
            if st["cur"] is None:
                st["cur"] = []
            st["cur"].append(ch)

        while i < n:
            c = s[i]
            nx = s[i + 1] if i + 1 < n else ""
            if closer is not None and c == closer:
                end_cmd("")
                self._pipelines(local)
                return i + 1
            if c in " \t\r\f":
                end_word()
                i += 1
            elif c == "\n":
                end_cmd("\n")
                i = self._heredoc_bodies(i + 1, heredocs, local[line_start:])
                heredocs = []
                line_start = len(local)
            elif c == "#" and st["cur"] is None and d in ("bash", "ps"):
                while i < n and s[i] != "\n":
                    i += 1
            elif d == "ps" and c == "<" and nx == "#":
                j = s.find("#>", i + 2)
                i = n if j < 0 else j + 2
            elif c == ";":
                end_cmd(";")
                i += 1
            elif c == "&":
                if nx == "&":
                    end_cmd("&&")
                    i += 2
                elif nx == ">" and d == "bash":
                    i = self._redirect(i + 1, st, heredocs, end_word)
                else:
                    end_cmd("&")
                    i += 1
            elif c == "|":
                if nx == "|":
                    end_cmd("||")
                    i += 2
                else:
                    end_cmd("|")
                    i += 2 if nx == "&" else 1
            elif c in "()":
                end_cmd(c)
                i += 1
            elif c == "{" and (st["cur"] is None or d == "ps"):
                end_cmd(c)
                i += 1
            elif c == "}" and (st["cur"] is None or d == "ps"):
                end_cmd(c)
                i += 1
            elif c in "<>":
                if st["cur"] is not None and "".join(st["cur"]).isdigit():
                    st["cur"] = None
                else:
                    end_word()
                if c == "<" and nx == "(":
                    i += 1
                else:
                    i = self._redirect(i, st, heredocs, end_word)
            elif c == "'":
                i = self._squote(i + 1, app)
            elif c == '"':
                i = self._dquote(i + 1, app, '"')
            elif c == "$" and nx == "(":
                app("$()")
                i = self.parse(i + 2, ")")
            elif c == "$" and nx == "{":
                j = s.find("}", i + 2)
                if j < 0:
                    raise ParseError("unterminated ${")
                for ch in s[i:j + 1]:
                    app(ch)
                i = j + 1
            elif c == "`":
                if d == "bash":
                    i = self._backtick(i + 1)
                    app("$()")
                elif d == "ps":
                    if nx == "\n":
                        i += 2
                    elif nx == "\r" and i + 2 < n and s[i + 2] == "\n":
                        i += 3
                    else:
                        if nx:
                            app(nx)
                        i += 2
                else:
                    app(c)
                    i += 1
            elif c == "\\" and d == "bash":
                if nx == "\n":
                    i += 2
                elif nx == "\r" and i + 2 < n and s[i + 2] == "\n":
                    i += 3
                elif nx == "" or nx in "~*" or not Parser.drops_backslash and (nx.isalnum() or nx in "._-"):
                    # `\~` and `\*` are plain characters in bash: without `\` they would look like home and a wildcard.
                    app("\\")
                    Parser.kept_backslash = True
                    i += 1
                else:
                    app(nx)
                    i += 2
            elif c == "^" and d == "cmd":
                if nx == "\n":
                    i += 2
                else:
                    if nx:
                        app(nx)
                    i += 2
            else:
                app(c)
                i += 1
        if closer is not None:
            raise ParseError("unterminated substitution")
        end_cmd("")
        self._heredoc_bodies(n, heredocs, local[line_start:])
        self._pipelines(local)
        return n

    def _squote(self, i, app):
        s, n = self.s, self.n
        while True:
            j = s.find("'", i)
            if j < 0:
                raise ParseError("unterminated single quote")
            for ch in s[i:j]:
                app(ch)
            if self.d == "ps" and j + 1 < n and s[j + 1] == "'":
                app("'")
                i = j + 2
                continue
            app("")
            return j + 1

    def _dquote(self, i, app, term):
        s, n, d = self.s, self.n, self.d
        app("")
        while i < n:
            c = s[i]
            nx = s[i + 1] if i + 1 < n else ""
            if term is not None and c == term:
                if d == "ps" and nx == '"':
                    app('"')
                    i += 2
                    continue
                return i + 1
            if c == "\\" and d == "bash":
                if nx == "\n":
                    i += 2
                elif nx and nx in '"\\$`':
                    app(nx)
                    i += 2
                else:
                    app("\\")
                    i += 1
            elif c == "`" and d == "ps":
                if nx:
                    app(nx if nx != "\n" else "")
                i += 2
            elif c == "`" and d == "bash":
                i = self._backtick(i + 1)
                app("$()")
            elif c == "$" and nx == "(" and d in ("bash", "ps"):
                app("$()")
                i = self.parse(i + 2, ")")
            else:
                app(c)
                i += 1
        if term is not None:
            raise ParseError("unterminated double quote")
        return n

    def _backtick(self, i):
        s, n = self.s, self.n
        buf = []
        while i < n:
            c = s[i]
            if c == "\\" and i + 1 < n and s[i + 1] in "`\\$":
                buf.append(s[i + 1])
                i += 2
                continue
            if c == "`":
                self.sub("".join(buf), "bash")
                return i + 1
            buf.append(c)
            i += 1
        raise ParseError("unterminated backtick")

    def _read_word_raw(self, i):
        """Read a heredoc delimiter word. Returns (word, quoted, i)."""
        s, n = self.s, self.n
        while i < n and s[i] in " \t":
            i += 1
        buf, quoted = [], False
        while i < n and s[i] not in " \t\r\n;&|<>()":
            c = s[i]
            if c in "'\"":
                j = s.find(c, i + 1)
                if j < 0:
                    raise ParseError("bad heredoc delimiter")
                buf.append(s[i + 1:j])
                quoted = True
                i = j + 1
            elif c == "\\":
                quoted = True
                if i + 1 < n:
                    buf.append(s[i + 1])
                i += 2
            else:
                buf.append(c)
                i += 1
        return "".join(buf), quoted, i

    def _redirect(self, i, st, heredocs, end_word):
        s, n, d = self.s, self.n, self.d
        if d == "bash" and s.startswith("<<<", i):
            st["rp"] = "<"
            return i + 3
        if d == "bash" and s.startswith("<<", i):
            i += 2
            strip = False
            if i < n and s[i] == "-":
                strip = True
                i += 1
            word, quoted, i = self._read_word_raw(i)
            if not word:
                raise ParseError("empty heredoc delimiter")
            heredocs.append((word, strip, quoted))
            return i
        start = i
        while i < n and s[i] in "<>|":
            i += 1
        mode = s[start:i]
        if i < n and s[i] == "&":
            i += 1
            j = i
            while j < n and (s[j].isdigit() or s[j] == "-"):
                j += 1
            if j > i:
                return j
        st["rp"] = mode
        return i

    def _heredoc_bodies(self, i, heredocs, line_cmds):
        s, n = self.s, self.n
        names = {norm_name(c.words[0]) for c in line_cmds if c.words} if heredocs else set()
        database = bool(heredocs) and any(norm_name(w) in DB_CLIENTS for c in line_cmds for w in c.words)
        for delim, strip, quoted in heredocs:
            lines = []
            while i < n:
                j = s.find("\n", i)
                j = n if j < 0 else j
                line = s[i:j].rstrip("\r")
                i = min(j + 1, n)
                if (line.lstrip("\t") if strip else line) == delim:
                    break
                lines.append(line)
            body = "\n".join(lines)
            if database and DROPS.search(body):
                self.notes.append(DESTROYS)
            if names & (SHELLS_BASH | SHELLS_PS | {"cmd"}):
                dialect = "ps" if names & SHELLS_PS else "bash"
                self.sub(body if quoted else self._unescaped(body), dialect)
            elif not quoted and ("$(" in body or "`" in body):
                p = Parser(body, "bash", self.out, self.depth + 1)
                p._dquote(0, lambda ch: None, None)
                self.notes.extend(p.notes)
        return i

    def _unescaped(self, text):
        """In bash's reading, `text` without the level of escapes that an unquoted heredoc or printf removes."""
        Parser.kept_backslash = Parser.kept_backslash or "\\" in text
        return re.sub(r"\\([\\$`])", r"\1", text) if Parser.drops_backslash else text

    def _pipelines(self, local):
        for k in range(1, len(local)):
            up, down = local[k - 1], local[k]
            if up.sep != "|" or not down.words:
                continue
            name = norm_name(down.words[0])
            if name not in STDIN_SHELLS or not is_stdin_shell(name, down.words[1:]):
                continue
            dialect = "ps" if name in SHELLS_PS or name in ("iex", "invoke-expression") else (
                "cmd" if name == "cmd" else "bash")
            uname = norm_name(up.words[0]) if up.words else ""
            if uname in ECHO_LIKE:
                script = " ".join(up.words[1:])
                if uname == "printf":
                    script = self._unescaped(script.replace("\\n", "\n"))
                self.sub(script, dialect)
            elif len(up.words) == 1 and not up.redirs:
                self.sub(up.words[0], dialect)
            else:
                self.notes.append("pipes unknown content into a shell (%s)" % name)


def is_stdin_shell(name, args):
    if name in ("iex", "invoke-expression"):
        return not args
    if name == "cmd":
        return not any(a.lower() in ("/c", "/k") for a in args)
    if name in SHELLS_PS:
        al = [a.lower() for a in args]
        if any(is_prefix(a, "-command", 2) for a in al):
            idx = [k for k, a in enumerate(al) if is_prefix(a, "-command", 2)][0]
            return idx + 1 < len(al) and al[idx + 1] == "-"
        return not any(not a.startswith("-") for a in al) and not any(
            is_prefix(a, "-file", 2) or is_prefix(a, "-encodedcommand", 2) for a in al)
    inline, rest = shell_operands(args)
    return not inline and not rest


def shell_operands(args):
    """Whether a bash-like shell gets -c, and the words after its options."""
    k, inline = 0, False
    while k < len(args) and args[k].startswith(("-", "+")):
        a = args[k]
        if a.startswith("--"):
            k += a in ("--rcfile", "--init-file")
        else:
            inline = inline or a[0] == "-" and "c" in a
            k += a.count("o") + a.count("O")  # each takes an option name: -euo pipefail
        k += 1
    return inline, args[k:]


def is_prefix(word, full, minlen):
    return len(word) >= minlen and full.startswith(word)


def norm_name(w):
    w = w.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".com"):
        if w.endswith(ext) and len(w) > len(ext):
            return w[: -len(ext)]
    return w


_HOME_VARS = re.compile(
    r"^(~|\$home|\$\{home\}|\$env:userprofile|\$\{env:userprofile\}|\$env:home|"
    r"%userprofile%|\$userprofile|\$\{userprofile\})(?=/|$)", re.I)


def _slashes(p):
    """Forward slashes, and no dots or spaces at the end of a name: Windows drops them."""
    return re.sub(r"([^./ *?\]])[. ]+(?=/|$)", r"\1", p.replace("\\", "/"))


def _np(p):
    p = _slashes(p)
    m = re.match(r"^/(?:mnt/|cygdrive/)?([a-zA-Z])(/|$)", p)
    if m:
        p = m.group(1) + ":/" + p[m.end():]
    m = re.match(r"^([a-zA-Z]):(?!/)", p)
    if m:
        p = m.group(1) + ":/" + p[2:]
    drive = ""
    if re.match(r"^[a-zA-Z]:/", p):
        drive, p = p[:2], p[2:]
    p = posixpath.normpath(p) if p else "/"
    if p.startswith("//"):
        p = "/" + p.lstrip("/")
    return (drive + p).lower()


def norm_path(raw, cwd):
    """Normalized lower-case absolute path, or None if it cannot be resolved."""
    p = raw.strip().replace("\\", "/")
    if not p:
        return None
    p = _HOME_VARS.sub(lambda m: HOME.replace("\\", "/"), p, count=1)
    if "$" in p or "%" in p:
        return None
    absolute = bool(re.match(r"^([a-zA-Z]:|/)", p))
    if not absolute:
        if cwd is None:
            return None
        p = cwd.rstrip("/") + "/" + p
    return _np(p)


def _protected():
    base = [_np(HOME), _np(HOME + "/.claude")] + [_np(x) for x in EXTRA_PROTECTED]
    out = set()
    for b in base:
        out.add(b)
        cur = b
        while True:
            parent = posixpath.dirname(cur) if not re.match(r"^[a-z]:/$", cur) else cur
            if parent == cur:
                break
            out.add(parent)
            cur = parent
    return out


PROTECTED = _protected()


def protected_hit(t, globs=True):
    """t: normalized path. True if deleting it recursively hits a protected path."""
    end = len(t)
    while t.endswith(("/*", "/."), 0, end):
        end -= 2
    t = t[:end] or "/"
    if t == "/" or re.match(r"^[a-z]:/?$", t) or t.endswith(":"):
        return True
    if posixpath.basename(t) == ".git":
        return True
    if any(ch in t for ch in "*?["):
        if not globs:
            return False
        if fnmatch.fnmatchcase(".git", posixpath.basename(t)):
            return True
        return any(fnmatch.fnmatchcase(p, t) for p in PROTECTED)
    t2 = t.rstrip("/")
    return t2 in PROTECTED or any(p.startswith(t2 + "/") for p in PROTECTED if t2)


GH_VERBS = {
    "create", "merge", "comment", "edit", "close", "reopen", "review", "ready",
    "delete", "upload", "fork", "rename", "archive", "unarchive", "sync", "run",
    "rerun", "cancel", "enable", "disable", "set", "add", "remove", "transfer",
    "lock", "unlock", "pin", "unpin", "develop", "update", "copy", "link",
    "unlink", "mark", "revert", "import",
}
GH_GROUPS = {"pr", "issue", "release", "repo", "workflow", "run", "label", "secret",
             "variable", "ruleset", "gist", "api", "cache", "project", "codespace",
             "ssh-key", "gpg-key", "org", "alias", "extension", "attestation"}
READONLY_CMDS = {
    "cat", "type", "get-content", "gc", "head", "tail", "less", "more", "grep", "egrep",
    "rg", "findstr", "select-string", "sls", "ls", "dir", "get-childitem", "gci",
    "test-path", "stat", "wc", "file", "jq", "diff", "fc", "cmp", "sha256sum",
    "get-filehash", "get-item", "gi", "resolve-path", "cd", "set-location", "sl",
    "echo", "write-output", "write-host", "printf",
}
SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "done", "fi",
                  "esac", "coproc"}
# Wrappers that run the command after their options: short and long options whose value is the next word.
WRAPPERS = {
    "sudo": ("CDRTUacghprtu", ("--chdir", "--chroot", "--close-from", "--command-timeout", "--group", "--host",
                               "--other-user", "--prompt", "--role", "--type", "--user")),
    "doas": ("Cau", ()),
    "env": ("CPSu", ("--chdir", "--split-string", "--unset")),
    "xargs": ("EIJLPRSadns", ("--arg-file", "--delimiter", "--max-args", "--max-chars", "--max-procs",
                              "--process-slot-var")),
    "timeout": ("ks", ("--kill-after", "--signal")),
    "nice": ("n", ("--adjustment",)),
    "stdbuf": ("eio", ("--error", "--input", "--output")),
    "time": ("fo", ("--format", "--output")),
    "exec": ("a", ()),
    "caffeinate": ("tw", ()),
    "nohup": ("", ()), "command": ("", ()), "builtin": ("", ()), "winpty": ("", ()), "call": ("", ()),
}
# Flags without a value. The command is also read as if the next word were one, so that
# `sudo -H unknown-wrapper rm -rf ~` is not hidden behind a program the guard does not know.
READ_TWICE = {"sudo": ("-H", "-P"), "xargs": ("-e", "-i", "-l", "-p")}
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SENSITIVE_MARKERS = (".claude/settings", ".claude/hooks", ".claude/claude.md",
                     "github_guard", ".github/workflows/")
# Changing these can switch a guard off, or plant instructions or programs for later sessions.
PERSISTENT = re.compile(
    r"(?:^|[/\s'\"=:,;(\[])(?:\.claude/(?:agents|skills|commands|agent-stack/(?:hooks|backup|off|delegation\.md|"
    r"data-dir\.txt|ai-log-exclude\.txt|explain-mode\.txt|install-manifest\.json|state/explain))|"
    r"\.mcp\.json|\.claude\.json)(?!\.?[\w-])")
PERSISTENT_PARENT = re.compile(r"(?:^|[/=])\.claude(?:/agent-stack(?:/state)?)?(?:/\*+)?$")
PERSISTENT_NAMES = ("agents", "skills", "commands", "rules", "agent-stack", "hooks", "backup", "off", "delegation.md",
                    "data-dir.txt", "ai-log-exclude.txt", "explain-mode.txt", "install-manifest.json", "state", "explain")
# The mere existence of `off` stops all logging; a file at `state/explain` stops explain_guard.
KILL_FILE = re.compile(r"\.claude/agent-stack/(?:off|state/explain)(?!\.?[\w-])")
PERSISTENT_REASON = ("shell command changes agents, skills, commands, MCP servers or this stack's own files, "
                     "which later sessions load")
# Text an agent has read can talk it into writing these in any project. Group 1: instruction files.
INSTRUCTION_NAMES = ("claude.md", "claude.local.md", "agents.md")
PLANTED = re.compile(r"(?:^|[/\s'\"`=:,;(\[>])(?:((?:claude(?:\.local)?|agents)\.md(?!\.?[\w/-])|"
                     r"\.claude/rules(?!\.?[\w-]))|\.git/hooks(?!\.?[\w-]))")
GIT_FOLDER = re.compile(r"(?:^|[/=])\.git(?:/\*+)?$")
INSTRUCTION_FILE = ("an instruction file (CLAUDE.md, CLAUDE.local.md, AGENTS.md or .claude/rules), "
                    "which later agent sessions can follow")
GIT_HOOK = "git hooks (.git/hooks), programs that git runs by itself on commands such as commit"
# Options followed by text or by a name to leave alone, for a command or a git subcommand.
MENTION_OPTIONS = {"sed": ("-e", "--expression"), "rsync": ("--exclude",), "tar": ("--exclude",),
                   "clean": ("-e", "--exclude"), "stash": ("-m", "--message")}
EXPLAIN_SCRIPT = "explain_guard"
WEAKER_MODE = re.compile(r"(?<!\w)(?:off|subagents)(?!\w)|[$%]")  # a variable can hold either word
STACK_HOOKS = ".claude/agent-stack/hooks/"
DELETERS = {"rm", "remove-item", "ri", "del", "erase", "rd", "rmdir", "unlink", "shred"}
MOVERS = {"mv", "move", "move-item", "mi", "ren", "rename", "rename-item", "rni"}
CONTENT_WRITERS = {"set-content", "sc", "add-content", "ac", "out-file", "tee-object", "new-item", "ni",
                   "set-item", "si"}
OTHER_CHANGERS = {"tee", "sponge", "truncate", "dd", "install", "ln", "mklink", "clear-content", "clc",
                  "clear-item", "cli", "chmod", "chown", "icacls", "set-acl"}
UNPACKERS = {"unzip", "expand-archive", "patch"}
COPIERS = {"cp", "copy", "copy-item", "cpi", "xcopy", "rsync", "scp"}
GIT_CHANGERS = {"checkout", "restore", "rm", "mv", "clean", "clone", "pull", "apply", "stash"}
GIT_RECORD = {"status", "diff", "log", "add", "commit"}
PYTHON = re.compile(r"(?:pyw?|pythonw?)[\d.]*")
INLINE_CODE = re.compile(r"(?:pyw?|pythonw?|node|perl|ruby)[\d.]*")
CODE_WRITES = re.compile(r"write|unlink|remove|rmtree|rename|os\.replace|copy|move|truncate|symlink|delete|rmsync|"
                         r"open\([^)]{0,300},\s*+(?:mode\s*+=\s*+)?['\"][^'\"]{0,3}[wax+]", re.I)
# Shell commands started from inline code: a way to start one, and a command that changes files.
CODE_SHELL = re.compile(r"system|popen|subprocess|child_process|exec|spawn", re.I)
CODE_SHELL_CHANGES = re.compile(r"['\"`;&|]\s*(?:sudo\s+)?(?:rm|rmdir|rd|del|erase|mv|ren|cp|tee|ln|dd|chmod|sed\s+-i|"
                                r"set-content|out-file)(?![\w-])|>\s*['\"]?[\w.~/$%:-]*"
                                r"(?:\.(?:claude|mcp|git[\\/])|claude\.(?:local\.)?md|agents\.md)", re.I)
# Options of each command that take a path, for values written without a space (`-o.claude/x`).
PATH_OPTIONS = {"curl": "o", "wget": "OP", "tar": "Cf", "unzip": "d", "patch": "do",
                "cp": "t", "mv": "t", "ln": "t", "install": "t"}
ABSOLUTE = re.compile(r"[~/\\$%]|[a-zA-Z]:")
BRACES = re.compile(r"(?<!\$)\{([^{},]*,[^{}]*)\}")
DOWNLOAD_TO = re.compile(r"-[a-zA-Z]*o|--output(?:-\w+)*|--directory-prefix|-(?i:outf\w*)")
GITHUB_HOSTS = ("api.github.com", "uploads.github.com")


# Risky actions outside GitHub. Every pattern below must stay linear on a 300,000-character command.
TASKS = "adds or changes something that Windows starts by itself (task, service, startup entry, profile or variable)"
SHIELDS = "weakens the antivirus or the firewall"
DESTROYS = "deletes data or infrastructure"
SENDS = "sends local data to another computer"
READS_SECRET = "reads a file that usually holds passwords or keys"
LOSES_WORK = "discards uncommitted changes, stashes or unmerged commits"
INSTALLS = "installs a named package or program: check its name and publisher"
INSTALLS_PLUGIN = "installs a plugin, which can bring hooks, commands and MCP servers with it"

DB_CLIENTS = {"psql", "mysql", "mariadb", "sqlite3", "sqlcmd", "invoke-sqlcmd", "duckdb", "clickhouse-client",
              "snowsql", "mongosh", "mongo"}
DROPS = re.compile(r"\b(?:drop|truncate)\s+[\"'`\[\w]|\.drop(?:database)?\(", re.I)
_DB_WORD = r"(?:^|[/\s;&|'\"])(?:%s)(?:\.exe)?(?=\s|$)" % "|".join(sorted(DB_CLIENTS))
AUTOSTART_KEYS = (r"currentversion/(?:policies/explorer/)?run(?:once|onceex|services|servicesonce)?(?:/|$)|"
                  r"currentversion/winlogon|currentcontrolset/services/|session manager/environment|"
                  r"(?:hkcu:?|hkey_current_user)/environment$")
SHIELD_SERVICES = r"(?:^|[,:])(?:windefend|wdnissvc|sense|mpssvc|wscsvc|securityhealthservice)(?=,|$)|windows defender"
# Command names; patterns that must all be found; the reason. The arguments are searched in lower case, one per
# line and with forward slashes, so `^` and `$` mark one argument. No pattern: the name alone is enough.
RISK_TABLE = [
    ("schtasks", (r"^[/-]{1,2}(?:create|change|delete)$",), TASKS),
    ("register-scheduledtask set-scheduledtask enable-scheduledtask disable-scheduledtask unregister-scheduledtask "
     "register-scheduledjob new-service set-service remove-service", (), TASKS),
    ("sc", (r"^(?:create|config|failure|delete|sdset)$",), TASKS),
    ("nssm", (r"^(?:install|set|remove)$",), TASKS),
    ("setx", (r"^[\w$%]",), TASKS),
    ("reg", (r"^(?:add|copy|restore|load)$", AUTOSTART_KEYS), TASKS),
    ("reg", (r"^import$",), TASKS),
    ("set-itemproperty sp new-itemproperty new-item ni set-item si copy-item", (AUTOSTART_KEYS,), TASKS),
    ("set-mppreference add-mppreference disable-netfirewallrule", (), SHIELDS),
    ("set-itemproperty sp new-itemproperty", (r"/windows defender",), SHIELDS),
    ("reg", (r"^(?:add|delete)$", r"/windows defender"), SHIELDS),
    ("set-netfirewallprofile", (r"(?:^|:)\$?(?:false|0)$",), SHIELDS),
    ("netsh", (r"firewall$", r"(?:^|=)(?:off|disable)$"), SHIELDS),
    ("sc net", (r"^stop$", SHIELD_SERVICES), SHIELDS),
    ("stop-service spsv", (SHIELD_SERVICES,), SHIELDS),
    (" ".join(DB_CLIENTS), (DROPS.pattern,), DESTROYS),
    ("docker podman docker-compose kubectl", (_DB_WORD, DROPS.pattern), DESTROYS),
    ("dropdb", (), DESTROYS),
    ("mysqladmin", (r"^drop$",), DESTROYS),
    ("redis-cli", (r"^flush(?:all|db)$",), DESTROYS),
    ("terraform tofu terragrunt pulumi cdk", (r"^destroy$",), DESTROYS),
    ("terraform tofu terragrunt", (r"^apply$", r"^--?destroy$"), DESTROYS),
    ("kubectl oc", (r"^delete$",), DESTROYS),
    ("helm", (r"^(?:uninstall|delete)$",), DESTROYS),
    ("docker podman", (r"^prune$",), DESTROYS),
    ("docker podman", (r"^volume$", r"^(?:rm|remove)$"), DESTROYS),
    ("docker podman docker-compose", (r"^down$", r"^(?:-v|--volumes)$"), DESTROYS),
    ("aws", (r"^(?:delete|terminate|purge)(?:-[\w-]+)?$|^r[mb]$",), DESTROYS),
    ("aws", (r"^sync$", r"^--delete$"), DESTROYS),
    ("gcloud gsutil az doctl eksctl heroku fly flyctl firebase netlify vercel wrangler",
     (r"^(?:[\w.-]+:)?(?:delete|destroy|purge|rm|rb)$",), DESTROYS),
    ("vercel", (r"^remove$",), DESTROYS),
    ("start-bitstransfer", (r"(?:^|:)upload$",), SENDS),
    ("winget choco scoop", (r"^(?:install|add)$",), INSTALLS),
    ("cinst", (), INSTALLS),
    ("claude", (r"\Aplugins?\n(?:install|i)$",), INSTALLS_PLUGIN),
]
RISKS = {}
for _names, _patterns, _reason in RISK_TABLE:
    for _name in _names.split():
        RISKS.setdefault(_name, []).append(([re.compile(p, re.M | re.I) for p in _patterns], _reason))

# Installers: the subcommand, options whose value is the next word (letters, names).
_NPM = ("--prefix", "--workspace", "--registry", "--cache", "--loglevel", "--omit", "--include", "--tag",
        "--userconfig", "--filter", "--dir", "--cwd")
_PIP = ("--requirement", "--constraint", "--editable", "--target", "--index-url", "--extra-index-url", "--index",
        "--find-links", "--prefix", "--root", "--python", "--group", "--extra", "--optional", "--directory",
        "--project", "--package", "--platform", "--python-version", "--only-binary", "--no-binary", "--cache-dir",
        "--timeout", "--retries", "--proxy", "--trusted-host", "--upgrade-strategy")
INSTALLERS = {
    "npm": (re.compile(r"(?:i|in|ins|inst|insta|instal|install|isnt|isnta|isntal|isntall|add) "), "Cw", _NPM),
    "pnpm": (re.compile(r"(?:add|install|i) "), "CF", _NPM),
    "yarn": (re.compile(r"(?:global |workspace \S+ )?add "), "", _NPM),
    "bun": (re.compile(r"(?:add|a|install|i) "), "", _NPM),
    "pip": (re.compile(r"install "), "rcetif", _PIP),
    "pipx": (re.compile(r"install "), "ip", _PIP),
    "uv": (re.compile(r"(?:pip install|tool install|add) "), "rceifpt", _PIP),
}
LOCAL_PACKAGE = re.compile(r"\.|[~/\\]|[a-z]:[/\\]|file:|(?:true|false)$|(?!.*://).*\.(?:whl|tgz|tar\.gz|zip)$", re.I | re.S)

WEB = {"curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm"}
CURL_OPTIONS = ("AbcCdDeEFHKmoPQrtTuUwxXyYz", (
    "--data", "--data-binary", "--data-ascii", "--data-raw", "--data-urlencode", "--json", "--form", "--form-string",
    "--upload-file", "--header", "--request", "--output", "--user", "--url", "--max-time", "--connect-timeout",
    "--write-out", "--user-agent", "--cookie", "--cookie-jar", "--retry"))
WGET_OPTIONS = ("OoPaeitTwUARDIXlQB", ("--post-file", "--body-file", "--post-data", "--body-data", "--method",
                                       "--header", "--output-document"))
COPY_OPTIONS = {"scp": ("cDFiJloPSX", ()), "rsync": ("efBMT", (
    "--rsh", "--exclude", "--include", "--filter", "--exclude-from", "--include-from", "--files-from", "--port",
    "--password-file", "--temp-dir", "--backup-dir", "--suffix", "--log-file", "--out-format", "--bwlimit", "--timeout",
    "--link-dest", "--chmod", "--chown", "--max-size", "--min-size", "--info", "--rsync-path"))}
CURL_FILE = {"-d": "@", "--data": "@", "--data-binary": "@", "--data-ascii": "@", "--json": "@", "-H": "@",
             "--header": "@", "--data-urlencode": "[^=]*@", "-F": "[^=]*=['\"]?[@<]", "--form": "[^=]*=['\"]?[@<]",
             "-T": ".", "--upload-file": "."}
LOCAL_URL = re.compile(r"(?:https?://)?(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::(?:\d+|\$\{?\w+\}?))?(?:[/?#]|$)", re.I)
# The atomic group tries only the last `@[`: trying each one is quadratic, and a hook that times out lets the call through.
REMOTE_PATH = re.compile(r"[^/\\:\s]{2,}:|(?>[^/\\:\s]+@(?=\[))?\[[^\]\s]+\]:|(?:scp|sftp|rsync)://")
BODY_OPTION = re.compile(r"-(?i:bod?y?|form)|-[a-zA-Z]*[dF]|--(?:data(?:-\w+)?|json|form|post-data|body-data)")
BODY_ATTACHED = re.compile(r"-(?i:body|form):|-[dF].|--(?:data(?:-\w+)?|json|form|post-data|body-data)=", re.S)

_SECRET_END = r"(?=$|[,:'\"\s)])"
SECRET = re.compile(
    r"(?:^|[/=:,@'\"\s(])(?:"
    r"\.env(?![\w.*-]*[.-](?:example|sample|template|tmpl|dist|defaults?|schema)" + _SECRET_END + r")(?:[.*?-][\w.*?-]*)?|"
    r"\.ssh(?:/(?!(?:[\w.*-]*\.pub|config|known_hosts[\w.]*|authorized_keys[\w.]*)" + _SECRET_END + r")[^/\s'\",:)]*)?|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)\w*(?:\.(?!pub" + _SECRET_END + r")\w+)?|[\w.-]+\.ppk|"
    r"\.aws(?:/(?:credentials)?)?|\.npmrc|\.pypirc|\.git-credentials)" + _SECRET_END)
SECRET_FOLDER = re.compile(r"/\.(?:ssh|aws)$")
# Readers whose first operand is a pattern or a script, not a file.
SEARCHERS = {"grep", "egrep", "fgrep", "rg", "findstr", "select-string", "sls", "jq", "yq", "sed", "awk", "gawk"}
READERS = SEARCHERS | {
    "cat", "type", "get-content", "gc", "head", "tail", "less", "more", "bat", "nl", "tac", "od", "xxd", "hexdump",
    "format-hex", "strings", "base64", "certutil", "cut", "sort", "uniq", "paste", "column", "diff", "fc", "cmp", "comm",
    "dd", "import-csv", "tar", "zip", "7z", "gzip", "compress-archive"}
LISTERS = {"find", "ls", "dir", "get-childitem", "gci", "get-item", "gi", "echo", "printf", "fd"}
QUIET = re.compile(r"-[^\WABCDdefmq]*q\w*|--quiet|--silent")  # the first class excludes q to stay linear
READ_CALL = re.compile(r"readall|openread|streamreader", re.I)
WRITE_CALL = re.compile(r"createshortcut|writeall|appendall", re.I)
UPLOAD_CALL = re.compile(r"\.upload(?:file|data)(?:async|taskasync)?$", re.I)
AUTOSTART_FILE = re.compile(r"start menu/programs/startup|shell:startup|\$\{?profile\b|microsoft\.\w+_profile\.ps1$|"
                            r"powershell/(?:[\w.]+/)?profile\.ps1$")
# `git checkout x.py` restores a file; a branch rarely ends like this.
PATH_LIKE = re.compile(r"^\.{1,2}(?:[/\\]|$)|^:/|[*?]|\.[A-Za-z]{2,5}$")


class Ctx:
    def __init__(self, cwd):
        self.cwd = norm_path(cwd, None) if cwd else None
        self.findings = []
        self.vars = {}  # simple shell assignments, used only to recognise PERSISTENT paths
        self.budget = MAX_WORK
        self.spare = MAX_WORK // 2  # for _risks

    def add(self, decision, reason):
        self.findings.append((decision, reason))

    def danger(self, reason, marked=True):
        self.add("ask", (DANGER if marked else "") + reason)


def check_script(text, dialect, ctx, depth):
    out = []
    try:
        p = Parser(text, dialect, out, depth)
        p.parse(0, None)
    except DepthError:
        ctx.danger("command nesting too deep to inspect")
        return
    except ParseError as e:
        if re.search(r"git|gh|rm|rd|del|remove-item|ri\b|curl|irm|iwr|invoke-|github|"
                     r"\.claude|\.mcp|push|eval|iex|bash|sh\b|cmd|powershell|pwsh", text, re.I):
            ctx.danger("command could not be parsed (%s)" % e)
        return
    for reason in p.notes:
        ctx.danger(reason)
    for c in out:
        try:
            analyze(c.words, c.redirs, c.dialect, ctx, depth)
        except DepthError:  # the commands after this one still have to be checked for hard blocks
            ctx.danger("command nesting too deep to inspect")
    _sensitive_flow(out, ctx)
    _risk_flow(out, ctx)


def _after_options(words, k, name):
    """Index of the first word after a wrapper's options, the string of `env -S`, the index for a second reading."""
    letters, names = WRAPPERS[name]
    second = None
    while k < len(words) and (words[k].startswith("-") or name == "env" and ASSIGNMENT.match(words[k])):
        a = words[k]
        k += 1
        if a.startswith("--"):
            option, attached, value = a.partition("=")
            if len(option) < 3 or not any(n.startswith(option) for n in names):
                continue
            splits = "--split-string".startswith(option)
        else:
            at = next((p for p, ch in enumerate(a) if ch in letters), 0) if a[0] == "-" else 0
            if not at:
                if second is None and a in READ_TWICE.get(name, ()):
                    second = k + 1
                continue
            attached = value = a[at + 1:]
            splits = a[at] == "S"
        if not attached:
            value = words[k] if k < len(words) else ""
            k += 1
        if name == "env" and splits:
            return k, value, k
    return k, None, second


def _wsl_command(words, k):
    """Index of the command `wsl` runs, and whether it runs without a shell."""
    while k < len(words) and words[k].startswith("-"):
        x = words[k].lower()
        k += 1
        if x in ("-e", "--exec", "--"):
            return k, x != "--"
        if x in ("-d", "--distribution", "-u", "--user", "--cd", "--shell-type", "--distribution-id"):
            k += 1
    return k, False


def _started_by_powershell(args):
    """The command line that Start-Process runs."""
    fp, arglist, k = None, [], 0
    while k < len(args):
        a, x = args[k], args[k].lower()
        if is_prefix(x, "-filepath", 2):
            fp = args[k + 1] if k + 1 < len(args) else None
            k += 2
        elif is_prefix(x, "-argumentlist", 2) or x == "-args":
            if k + 1 < len(args):
                arglist.append(args[k + 1])
            k += 2
        elif x.startswith("-"):
            k += 2 if x == "-ea" or any(is_prefix(x, f, 3) for f in (
                "-verb", "-workingdirectory", "-windowstyle", "-credential", "-redirectstandardoutput",
                "-redirectstandarderror", "-redirectstandardinput", "-erroraction")) else 1
        else:
            if fp is None:
                fp = a
            else:
                arglist.append(a)
            k += 1
    return [fp] + [t for part in arglist for t in re.split(r"[,\s]+", part) if t] if fp else []


def _unwrap(words, redirs, dialect, ctx, depth):
    """Words and dialect of the command behind assignments, shell keywords and wrappers."""
    k, unwrapped, first = 0, 0, True
    while k < len(words):
        w, name = words[k], norm_name(words[k])
        # Past the limit the command already asks, so only a hard block still matters.
        inspect = unwrapped <= MAX_WRAPPERS
        started = name in ("start-process", "saps") or name == "start" and dialect == "ps"
        if dialect != "ps" and ASSIGNMENT.match(w):
            if inspect:
                _assign(ctx, *w.split("=", 1))
            k += 1
        elif name in SHELL_KEYWORDS:
            k += 1
        elif dialect == "ps" and k + 1 < len(words) and words[k + 1] in ("=", "+=", "-="):
            if inspect:
                _assign(ctx, w.strip("${}"), " ".join(words[k + 2:]))
            k += 2
        elif name in WRAPPERS or name == "start" or started or name == "wsl" and _wsl_command(words, k + 1)[1]:
            # The first look covers the redirects and the words of the later ones; they add only their own name.
            _sensitive(words[k:] if first else words[k:k + 1], redirs if first else [], ctx)
            first = False
            if started:
                if not inspect and not _spend(ctx, 4 * (len(words) - k)):
                    raise DepthError()
                words, redirs, k = _started_by_powershell(words[k + 1:]), [], 0
            elif name == "start":
                k += 1
                while k < len(words) and (words[k].startswith("/") or words[k] == ""):
                    k += 2 if words[k].lower() in ("/d", "/node", "/affinity", "/machine") else 1
            elif name == "wsl":
                k, dialect = _wsl_command(words, k + 1)[0], "bash"
            else:
                k, split, second = _after_options(words, k + 1, name)
                if second and second < len(words) and ctx.budget >= 0 and _spend(
                        ctx, 10 * sum(len(a) + 1 for a in words[second:] + redirs)):
                    cwd = ctx.cwd
                    analyze([w] + words[second:], redirs, dialect, ctx, depth)
                    ctx.cwd = cwd
                if split is not None:
                    check_script(" ".join(["env", split] + [shlex.quote(a) for a in words[k:]]), "bash", ctx, depth + 1)
                    return [], dialect
                k += name == "timeout"  # the duration
        else:
            break
        unwrapped += 1
        if unwrapped == MAX_WRAPPERS + 1:
            ctx.danger("command nesting too deep to inspect")
    return words[k:], dialect


def analyze(words, redirs, dialect, ctx, depth):
    words, dialect = _unwrap(words, redirs, dialect, ctx, depth)
    if not words:
        _sensitive(words, redirs, ctx)
        _risks(words, redirs, dialect, ctx)
        return
    w0 = words[0]
    name = norm_name(w0)
    args = words[1:]
    al = [a.lower() for a in args]
    if name == "for" or name == "select":
        if len(args) > 2:
            _assign(ctx, args[0], " ".join(_with_braces(args[2:], ctx)))
        return  # loop header; the body is a separate command after ';'/'do'
    _sensitive(words, redirs, ctx)
    _risks(words, redirs, dialect, ctx)

    if ("$" in w0 or "%" in w0) and name not in ("$()",):
        if any(a in ("push",) or a in GH_GROUPS for a in al):
            ctx.add("ask", "indirect command name with GitHub-like arguments")
        return

    if name in ("eval",):
        return check_script(" ".join(args), "bash", ctx, depth + 1)
    if name in ("iex", "invoke-expression"):
        parts = [a for a, x in zip(args, al) if not is_prefix(x, "-command", 2)]
        if parts:
            check_script(" ".join(parts), "ps", ctx, depth + 1)
        return
    if name in SHELLS_BASH:
        inline, rest = shell_operands(args)
        if inline and rest:
            check_script(rest[0], "bash", ctx, depth + 1)
        return  # script file: out of scope
    if name == "wsl":
        k = _wsl_command(args, 0)[0]
        if k < len(args):
            check_script(" ".join(args[k:]), "bash", ctx, depth + 1)
        return
    if name in SHELLS_PS:
        k = 0
        while k < len(args):
            x = al[k]
            if is_prefix(x, "-command", 2):
                rest = args[k + 1:]
                if rest and rest != ["-"]:
                    check_script(" ".join(rest), "ps", ctx, depth + 1)
                return
            if is_prefix(x, "-encodedcommand", 2):
                try:
                    txt = base64.b64decode(args[k + 1], validate=True).decode("utf-16-le")
                except Exception:
                    ctx.danger("undecodable PowerShell -EncodedCommand")
                    return
                return check_script(txt, "ps", ctx, depth + 1)
            if is_prefix(x, "-file", 2):
                return
            if x in ("-ex", "-ep", "-w", "-wd", "-v", "-if", "-of") or any(
                    is_prefix(x, f, 3) for f in ("-executionpolicy", "-windowstyle",
                                                 "-workingdirectory", "-version",
                                                 "-inputformat", "-outputformat",
                                                 "-configurationname", "-settingsfile",
                                                 "-custompipename")):
                k += 2
                continue
            if x.startswith("-"):
                k += 1
                continue
            return check_script(" ".join(args[k:]), "ps", ctx, depth + 1)
        return
    if name == "cmd":
        def cj(parts):
            # Quoting was lost by the outer parse and cmd's own quote stripping is
            # quirky, so inspect both readings: re-quoted and plain-joined.
            # Nested cmd doubles the work per level, so the re-quoted reading has a budget.
            saved, plain = ctx.cwd, " ".join(parts)
            if _spend(ctx, 8 * len(plain)):
                check_script(" ".join('"%s"' % p if re.search(r"\s", p) else p
                                      for p in parts), "cmd", ctx, depth + 1)
            ctx.cwd = saved
            check_script(plain, "cmd", ctx, depth + 1)
        for k, x in enumerate(al):
            if x in ("/c", "/k", "/r"):
                return cj(args[k + 1:])
            if x.startswith(("/c", "/k")) and len(x) > 2 and not x.startswith("/c:"):
                return cj([args[k][2:]] + args[k + 1:])
        return

    if name in ("cd", "chdir", "pushd", "set-location", "sl", "push-location"):
        targets = [a for a, x in zip(args, al)
                   if (x == "-" or not x.startswith("-")) and x not in ("/d",)]
        if not targets:
            ctx.cwd = _np(HOME)
        elif targets[0] == "-":
            ctx.cwd = None
        else:
            ctx.cwd = norm_path(targets[0], ctx.cwd)
            if len(ctx.cwd or "") > MAX_CWD:  # every later relative path would cost this much
                ctx.cwd = None
                ctx.danger("command too large to inspect")
        return

    if name == "git":
        return _git(args, ctx)
    if name == "gh":
        return _gh(args, ctx)
    if name in ("curl", "invoke-restmethod", "irm", "invoke-webrequest", "iwr", "wget"):
        return _http(name, w0, args, dialect, ctx)
    if name in ("rm", "remove-item", "ri", "del", "erase", "rd", "rmdir"):
        return _delete(name, args, ctx)


def _spend(ctx, chars):
    """False once the command has used up MAX_WORK. A hook that times out lets the call through, so ask instead."""
    if ctx.budget >= 0:
        ctx.budget -= chars
        if ctx.budget < 0:
            ctx.danger("command too large to inspect")
    return ctx.budget >= 0


def _expand(word, ctx):
    def value(m):
        known = ctx.vars.get(m[1].lower(), m[0])
        return known if _spend(ctx, len(known)) else m[0]
    return re.sub(r"\$\{?(\w+)\}?", value, word) if "$" in word else word


def _assign(ctx, name, value):
    ctx.vars[name.lower()] = _expand(value, ctx)


def _resolved(word, ctx):
    # Charged before the word is expanded: 40 is the fixed cost of a short word.
    if not _spend(ctx, 40 + len(word) + len(ctx.cwd or "")):
        return ""
    word = _expand(word, ctx)
    return (None if word.startswith("-") else norm_path(word, ctx.cwd)) or _np(word)


def _with_braces(words, ctx):
    """`words` with what bash makes of `{a,b}` in each of them put after it."""
    if not any("{" in word for word in words):
        return words
    out = []
    for word in words:
        out.append(word)
        if "{" not in word or re.search(r"[\s'\"(]", word):
            continue
        todo = [word]
        while todo:
            w = todo.pop()
            m = BRACES.search(w)
            parts = m[1].split(",") if m else []
            if m and _spend(ctx, len(parts) * (40 + len(w))):
                todo += [w[:m.start()] + part + w[m.end():] for part in reversed(parts)]
            elif w != word:
                out.append(w)
    return out


def _split_path_options(name, args):
    """`args` with the path in `-o.claude/x` repeated as a word of its own."""
    if name not in PATH_OPTIONS:
        return args
    pattern = re.compile(r"(-[a-zA-Z]*[%s])((?:[a-zA-Z]:)?[.~/\\$].*)" % PATH_OPTIONS[name], re.S)
    out = []
    for a in args:
        m = pattern.fullmatch(a)
        out += [a, m[1], m[2]] if m else [a]
    return out


def _git_folder(options):
    """The folder that `git -C` options lead to, as a prefix for relative paths."""
    parts = []
    for prev, a in zip(options, options[1:]):
        if prev == "-C" and a:
            if ABSOLUTE.match(a):
                parts = []
            parts.append(a + "/")
    return "".join(parts)


def _first(reasons):
    return next(filter(None, reasons), None)


def _protects(path, word, parent):
    """Why changing the normalized `path`, taken from `word`, needs a question, or None."""
    if PERSISTENT.search(path) or parent and PERSISTENT_PARENT.search(path):
        return PERSISTENT_REASON
    if isinstance(word, Mention):
        return None
    m = PLANTED.search(path)
    if m or parent and GIT_FOLDER.search(path):
        return "shell command changes " + (INSTRUCTION_FILE if m and m[1] else GIT_HOOK)
    return None


def _persistent(word, ctx, parent=False):
    """Why changing the path `word` needs a question (with `parent`, also a folder that holds such paths), or None."""
    return _protects(_resolved(word, ctx), word, parent)


def _mark_mentions(name, args):
    """`args` with exclusions, messages and `sed` scripts turned into Mention."""
    if name == "git":
        k = _git_subcommand(args)
        name = args[k].lower() if k is not None else name
    options = MENTION_OPTIONS.get(name, ("-exclude",) if name in DELETERS | MOVERS else ())
    if not options:
        return args
    marked = [prev in options or prev.lower() == "-exclude" in options
              or "--exclude" in options and a.startswith("--exclude=") for prev, a in zip([""] + args, args)]
    if name == "sed":
        first = next((k for k, a in enumerate(args) if not a.startswith("-")), 0)
        # With a script attached to its option the first operand is already a file.
        if args and not any(re.match(r"-[a-zA-Z]*[ef].|--[ef][a-z-]*=", a) for a in args[:first]):
            marked[first] = True
        marked = [m and not re.search(r"w\s", a) for m, a in zip(marked, args)]  # `w file` in a script writes
    return [Mention(a) if m else a for m, a in zip(marked, args)]


def _written_by_powershell(args):
    """Path arguments of Set-Content and its relatives, without the text being written."""
    out, positional = [], 0
    named = any(a.lower() in ("-path", "-literalpath", "-filepath") for a in args)  # then the rest is the text
    for prev, a in zip([""] + args, args):
        if a.startswith("-"):
            out.append(a)
        elif prev.startswith("-"):
            if not is_prefix(prev.lower(), "-value", 2) and not is_prefix(prev.lower(), "-inputobject", 3):
                out.append(a)
        else:
            positional += 1
            if positional == 1:
                out.append(Mention(a) if named else a)
    return out


def _copy_changes(name, args, ctx):
    options = [a for a in args if a.startswith("-")]
    values = [a for prev, a in zip([""] + args, args)
              if not a.startswith("-") and not re.fullmatch(r"/[a-zA-Z](?::\S*)?", a)
              and prev.lower() not in ("-filter", "-include", "-exclude", "-erroraction", "-ea")]
    dest = next((a for prev, a in zip(args, args[1:]) if prev == "--target-directory"
                 or name == "cp" and re.fullmatch(r"-[a-zA-Z]*t", prev)
                 or is_prefix(prev.lower(), "-destination", 3)), None) or next(
        (a.split("=", 1)[1] for a in options if a.startswith("--target-directory=")), None)
    if dest is None:
        dest = values.pop() if len(values) > 1 else "."
    why = _first(_persistent(a, ctx) for a in options + [dest])
    if why:
        return why
    folder = _resolved(dest, ctx)
    holds = PERSISTENT_PARENT.search(folder) or GIT_FOLDER.search(folder)
    # `cp -r template/.claude .` names the target only through its source.
    if not holds and not re.search(r"(?:^|[\\/])(?:\.{1,2}|)$", _expand(dest, ctx)):
        return None
    contents = name == "xcopy" or "-T" in options  # once: per value it made a long command outlast the hook timeout
    return _first(_lands_on_persistent(source, folder, holds, contents, ctx)
                  for v in values if v != dest for source in (_expand(v, ctx).split() if "$" in v else [v]))


def _lands_on_persistent(source, folder, holds, contents, ctx):
    """Why copying `source` into `folder` needs a question, or None; with `contents`, what is inside it is copied."""
    base = re.split(r"[\\/]", source.rstrip("\\/"))[-1].lower()
    if not _spend(ctx, 40 + len(folder) + len(base)):
        return None
    names = [base]
    if holds:
        if contents or source.endswith(("/", "\\")) or base in (".", "..") or "{" in base or len(base) > 255:
            base = "*"  # the names are unknown, or no file can have this one
        if any(ch in base for ch in "*?[") and _spend(ctx, 2000):  # compiling a pattern is slow
            names += [n for n in PERSISTENT_NAMES if fnmatch.fnmatchcase(n, base)]
    return _first(_protects(folder + "/" + n, source, True) for n in names)


def _not_excluded(args):
    return [a for prev, a in zip([""] + args, args)
            if prev not in ("-e", "--exclude") and not a.startswith("--exclude")]


def _changes_persistent(words, ctx):
    """Why a command that writes, moves or deletes a path needs a question, or None. Unknown commands count as readers."""
    name = norm_name(words[0])
    args = _mark_mentions(name, _split_path_options(name, words[1:]))
    # A change to one of `folders` changes everything in it; `created` matters only for KILL_FILE.
    targets, folders, created = [], [], []
    if name in COPIERS:
        return _copy_changes(name, args, ctx)
    if name in DELETERS or name in MOVERS or name in UNPACKERS:
        targets = folders = args
    elif name in OTHER_CHANGERS:
        targets = args
    elif name == "robocopy":
        paths = [k for k, a in enumerate(args) if not re.match(r"//?[a-zA-Z]+(?::|$)", a)]
        targets, folders = args, [args[k] for k in paths[:2]]
        if len(paths) > 1 and not {a.lower().lstrip("/") for a in args} & {"mov", "move"}:
            targets, folders = args[:paths[0]] + args[paths[0] + 1:], folders[1:]
    elif name in ("touch", "mkdir", "md"):
        created = args
    elif name in CONTENT_WRITERS:
        targets = _written_by_powershell(args)
        if name in ("new-item", "ni"):
            leaf = next((a for prev, a in zip(args, args[1:]) if is_prefix(prev.lower(), "-name", 2)), "")
            created = targets + [t + "/" + leaf for t in targets[:8]]
            if "directory" in (a.lower() for a in args):
                targets = []
    elif name in ("sed", "perl", "yq"):
        if any(re.match(r"-[a-zA-Z0]*i|--in-?place", a) for a in args):
            targets = args
    elif name == "git":
        k = _git_subcommand(args)
        if k is not None and args[k].lower() in GIT_CHANGERS:
            targets = args[:k] + args[k + 1:] + ["."]
            folders = [Mention(a) for a in _not_excluded(targets)]  # git does not write hooks into `.git`
        else:
            outputs = [a.removeprefix("--output=") for prev, a in zip([""] + args, args)
                       if prev == "--output" or a.startswith("--output=")]
            folder = _git_folder(args[:k]) if outputs else ""
            targets = (a if ABSOLUTE.match(a) else folder + a for a in outputs)
    elif name == "tar":
        if "--extract" in args or any("x" in a and re.fullmatch(r"-[a-zA-Z]+", a)
                                      for a in ["-" + "".join(args[:1])] + args):
            targets, folders = args, _not_excluded(args)
    elif name in ("curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm"):
        targets = [a for a in args if a.startswith("-")] + [
            a for prev, a in zip(args, args[1:])
            if DOWNLOAD_TO.fullmatch(prev) or name == "wget" and re.fullmatch(r"-[a-zA-Z]*[OP]", prev)]
    elif name == "find":
        rest = [a for a in args if a not in ("-L", "-H", "-P")]
        roots = rest[:next((k for k, a in enumerate(rest) if a.startswith("-")), len(rest))] or ["."]
        if "-delete" in args:
            targets, folders = args, roots
        for k, a in enumerate(args):
            if a in ("-exec", "-execdir", "-ok", "-okdir") and args[k + 1:]:
                # The parser ends the command at `{}`, so the searched paths are put back at the end.
                # Not `-path ./.claude -prune`: a pattern can also name what to leave alone.
                named = [r for r in args[:k] if not r.startswith("-") and _persistent(r, ctx)]
                inner = args[k + 1:] + named + roots
                why = norm_name(inner[0]) != "find" and _changes_persistent(inner, ctx)  # no unbounded recursion
                if why:
                    return why
                break
    elif name == "claude":
        adds = args[:1] == ["mcp"] and args[1:2] != [] and args[1].startswith(("add", "remove"))
        return PERSISTENT_REASON if adds else None
    elif INLINE_CODE.fullmatch(name):
        code = _inline_code(args)
        targets = [a for a in code if CODE_WRITES.search(a) or CODE_SHELL.search(a) and CODE_SHELL_CHANGES.search(a)]
        created = [a for a in code if re.search(r"touch|mkdir", a, re.I)]
    return (_first(_persistent(t, ctx) for t in targets) or _first(_persistent(f, ctx, parent=True) for f in folders)
            or (PERSISTENT_REASON if any(KILL_FILE.search(_resolved(c, ctx)) for c in created) else None))


def _sensitive_flow(cmds, ctx):
    """Deletes and moves that get their path from the command before them."""
    piped = None
    for k, c in enumerate(cmds):
        name = norm_name(c.words[0]) if c.words else ""
        names = {norm_name(w) for w in c.words} if name == "xargs" else {name}
        before = cmds[k - 1] if k else None
        joined = name == "join-path" and before and before.sep == "(" and before.words and norm_name(
            before.words[0]) in DELETERS | MOVERS | CONTENT_WRITERS
        why = piped if names & (DELETERS | MOVERS) else None
        why = why or joined and _first(_persistent(w, ctx) for w in c.words)
        if why:
            ctx.danger(why)
        found = c.sep == "|" and _first(_persistent(w, ctx) for w in _with_braces(c.words[1:], ctx))
        if found:
            piped = found
        elif c.sep not in ("|", "{", "}", "(", ")"):
            piped = None


def _only_names_hooks(name, args):
    """Positions in `args` that may name an installed hook: running or committing it does not change it."""
    if name == "git":
        k = _git_subcommand(args)
        if k is not None and args[k].lower() in GIT_RECORD and not any(a.startswith("--out") for a in args):
            return range(k + 1, len(args))
    if PYTHON.fullmatch(name):
        for k, a in enumerate(args):
            if not a.startswith("-"):
                return range(k, k + 1)
            if a == "-" or not a.startswith("--") and ("c" in a or "m" in a):
                break  # code from -c, a module or stdin: the paths after it are data
    return range(0)


def _weakens_explanations(name, words, ctx):
    """Whether a command that is not a reader or git names explain_guard.py and then a weaker mode."""
    if name == "git" or name in READONLY_CMDS:
        return False
    tail = _expand(" ".join(words), ctx).lower().partition(EXPLAIN_SCRIPT)[2]
    return bool(WEAKER_MODE.search(tail))


def _sensitive(words, redirs, ctx):
    words = words[:1] + _with_braces(words[1:], ctx)
    name, args = norm_name(words[0]) if words else "", words[1:]
    harmless = _only_names_hooks(name, args)

    def hit(w, k=None):
        lw = w.lower()
        if "claude" not in lw and "github" not in lw:  # every marker has one of them
            return False
        lw = _slashes(lw)
        return any(m in lw for m in SENSITIVE_MARKERS) and not (k in harmless and STACK_HOOKS in lw)
    if any(hit(r) for r in redirs):
        ctx.danger("shell redirect writes to Claude settings/hooks/guard/workflow file")
        return
    if words and name not in READONLY_CMDS and (hit(words[0]) or any(hit(a, k) for k, a in enumerate(args))):
        ctx.danger("shell command touches Claude settings/hooks/guard/workflow file")
        return
    why = _first(_persistent(r, ctx) for r in redirs if not isinstance(r, ReadTarget)) or (
        words and _changes_persistent(words, ctx))
    if why:
        ctx.danger(why)
    if words and _weakens_explanations(name, words, ctx):
        ctx.danger("switches off or narrows the check that commands are explained")


def _options(args, letters, names):
    """(option, value) pairs of a command line; an operand has the option ''."""
    out, k = [], 0
    while k < len(args):
        a = args[k]
        k += 1
        if a == "--":
            return out + [("", x) for x in args[k:]]
        if a.startswith("--"):
            option, attached, value = a.partition("=")
            follows = not attached and option in names
        elif a.startswith("-") and len(a) > 1:
            at = next((p for p, ch in enumerate(a) if p and ch in letters), 0)
            out += [("-" + ch, "") for ch in a[1:at or len(a)]]
            if not at:
                continue
            option, value = "-" + a[at], a[at + 1:]
            follows = not value
        else:
            option, value, follows = "", a, False
        if follows:
            value = args[k] if k < len(args) else ""
            k += 1
        out.append((option, value))
    return out


def _stays_local(name, args):
    """Whether every address in a web request is this computer."""
    if name in ("curl", "wget"):
        pairs = _options(args, *(CURL_OPTIONS if name == "curl" else WGET_OPTIONS))
        if any(option in ("-x", "-K") for option, _ in pairs):  # a proxy or a file with more addresses
            return False
        urls = [value for option, value in pairs if option in ("", "--url")]
    else:
        urls = [a for a in args if "://" in a or LOCAL_URL.match(a)]
    return bool(urls) and all(LOCAL_URL.match(u) for u in urls)


def _sends_file(name, args, dialect):
    if name == "sftp":  # its uploads come from stdin or a batch file
        return any(not a.startswith("-") for a in args)
    if name in COPY_OPTIONS:
        operands = [value for option, value in _options(args, *COPY_OPTIONS[name]) if not option]
        unknown = name == "scp" and operands and "$" in operands[-1] and not any(map(REMOTE_PATH.match, operands))
        return len(operands) > 1 and bool(unknown or REMOTE_PATH.match(operands[-1]))
    if name not in WEB:
        return False
    sends = False
    if name == "curl":
        sends = any(option in CURL_FILE and re.match(CURL_FILE[option], value)
                    for option, value in _options(args, *CURL_OPTIONS))
    elif name == "wget":
        sends = any(option in ("--post-file", "--body-file") for option, _ in _options(args, *WGET_OPTIONS))
    if dialect == "ps" or name not in ("curl", "wget"):
        sends = sends or any(is_prefix(a.lower().partition(":")[0], "-infile", 3) for a in args)
    return sends and not _stays_local(name, args)


def _secret(word, ctx):
    text = _slashes(word).lower()
    if ctx.cwd and SECRET_FOLDER.search(ctx.cwd):
        text = ctx.cwd[-5:] + "/" + text
    return bool(SECRET.search(text))


def _files_read(name, args):
    """The arguments of a reader that can be files, without its pattern or script."""
    out = [a for prev, a in zip([""] + args, args) if prev != "--exclude" and not a.startswith("--exclude")]
    if name not in SEARCHERS:
        return out
    named = [k for k, a in enumerate(out)
             if a in ("-e", "--regexp", "--expression") or is_prefix(a.lower(), "-pattern", 3)]
    if named:
        skip = {k + 1 for k in named}
        return [a for k, a in enumerate(out) if k not in skip]
    if any(a in ("-f", "--file") or a.lower().startswith(("--regexp=", "--file=", "/c:", "/g:")) for a in out):
        return out
    for k, a in enumerate(out):
        if not a.startswith("-") and not (name == "findstr" and re.match(r"//?[a-zA-Z]+$", a)) and (
                not k or out[k - 1].lower() not in ("-path", "-literalpath")):
            return out[:k] + out[k + 1:]
    return out


def _inline_code(args):
    """The arguments of an interpreter that hold code."""
    return [a for prev, a in zip([""] + args, args) if re.fullmatch(r"-[a-zA-Z]*[cep]|--eval|--print", prev)
            or re.match(r"-[a-zA-Z]*[cep]|--(?:eval|print)=", a)]


def _reads_secret(name, args, ctx):
    if name == "find":
        k = next((k for k, a in enumerate(args) if a in ("-exec", "-execdir", "-ok", "-okdir")), len(args))
        return k + 1 < len(args) and norm_name(args[k + 1]) in READERS and any(_secret(a, ctx) for a in args)
    if INLINE_CODE.fullmatch(name):
        return any(_secret(a, ctx) for a in _inline_code(args))
    if name in COPIERS or name in MOVERS:
        operands = [a for a in _with_braces(args, ctx) if not a.startswith("-")]
        # A copy that keeps a secret's name still asks when it is read.
        return len(operands) > 1 and any(_secret(a, ctx) for a in operands[:-1]) and not (
            _secret(operands[-1], ctx) or re.search(r"(?:^|[/\\])\.{0,2}$", operands[-1]))
    if name not in READERS or name in ("sed", "yq") and any(re.match(r"-[a-zA-Z]*i|--in-?place", a) for a in args) or (
            name in ("grep", "egrep", "fgrep", "rg") and any(QUIET.fullmatch(a) for a in args)):
        return False
    return any(_secret(a, ctx) for a in _files_read(name, _with_braces(args, ctx)))


def _written(name, args):
    """Paths a common command writes to."""
    if name in CONTENT_WRITERS:
        return _written_by_powershell(args)
    if name in COPIERS or name in MOVERS:
        named = [a for prev, a in zip(args, args[1:]) if is_prefix(prev.lower(), "-destination", 3)]
        return named or [a for a in args if not a.startswith("-")][1:]
    if name in WEB:
        return [a for prev, a in zip(args, args[1:]) if DOWNLOAD_TO.fullmatch(prev) or name == "wget" and prev == "-O"]
    return args if name in OTHER_CHANGERS else []


def _installs_package(name, args):
    if PYTHON.fullmatch(name):
        k = next((k for k, a in enumerate(args) if a == "-m" or not a.startswith("-")), len(args))
        if args[k:k + 2] != ["-m", "pip"]:
            return False
        name, args = "pip", args[k + 2:]
    name = "pip" if re.fullmatch(r"pip[\d.]+", name) else name
    if name not in INSTALLERS:
        return False
    subcommand, letters, names = INSTALLERS[name]
    pairs = _options(args, letters, names)
    operands = [value for option, value in pairs if not option]
    m = subcommand.match(" ".join(operands[:4]) + " ")
    if not m:
        return False
    packages = operands[m[0].count(" "):] + [value for option, value in pairs if "://" in value and option in (
        "-r", "-e", "-c", "--requirement", "--editable", "--constraint")]
    return any(not LOCAL_PACKAGE.match(p) for p in packages)


def _risks(words, redirs, dialect, ctx):
    """Asks about risky actions outside GitHub: autostart, protection, destruction, leaks, secrets, installs."""
    # A budget of its own: resolving variables here must not turn a later hard block into a question.
    ctx.budget, ctx.spare = ctx.spare, ctx.budget
    name = norm_name(words[0]) if words else ""
    args = [_expand(a, ctx) for a in words[1:]]
    if name in RISKS:
        given = [r for r in redirs if isinstance(r, ReadTarget)] if name in DB_CLIENTS else []  # `psql <<< "drop ..."`
        line = "\n".join(args + given).replace("\\", "/")
        for patterns, reason in RISKS[name]:
            if all(p.search(line) for p in patterns):
                ctx.danger(reason, reason != INSTALLS)
    if _installs_package(name, args):
        ctx.add("ask", INSTALLS)
    if _sends_file(name, args, dialect):
        ctx.danger(SENDS)
    if _reads_secret(name, args, ctx) or any(isinstance(r, ReadTarget) and _secret(_expand(r, ctx), ctx) for r in redirs):
        ctx.danger(READS_SECRET)
    written = _written(name, args) + [_expand(r, ctx) for r in redirs if not isinstance(r, ReadTarget)]
    if any(AUTOSTART_FILE.search(_slashes(w).lower()) for w in written):
        ctx.danger(TASKS)
    ctx.budget, ctx.spare = ctx.spare, ctx.budget


def _has_dynamic_body(words):
    return any("$" in a and (BODY_OPTION.fullmatch(prev) or BODY_ATTACHED.match(a)) for prev, a in zip(words, words[1:]))


def _risk_flow(cmds, ctx):
    """Risky actions spread over neighbouring commands: `$(...)`, `(...)`, assignments and pipes."""
    captured = []  # whether the output of the file reader in cmds[k] is kept as a value
    carried = False
    for k, c in enumerate(cmds):
        first = c.words[0] if c.words else ""
        assigned = c.dialect == "ps" and (c.words[1:2] == ["="] or "=" in first)
        source = c.words[2] if c.words[1:2] == ["="] and len(c.words) > 2 else first.rpartition("=")[2]
        reads = carried or norm_name(source) in READERS | {"get-item", "gi"} or bool(READ_CALL.search(source)) or (
            not c.words and any(isinstance(r, ReadTarget) for r in c.redirs))
        inner = assigned or k and cmds[k - 1].sep == "(" or c.sep == "" and k + 1 < len(cmds)
        captured.append(bool(reads and inner))
        carried = reads and c.sep == "|"
    seen = piped = False
    for k, c in enumerate(cmds):
        words = c.words[2:] if c.words[1:2] == ["="] else c.words
        name, last = norm_name(words[0]) if words else "", words[-1] if words else ""
        after = cmds[k + 1:k + 13]
        if name in WEB and (seen and _has_dynamic_body(words) or c.sep in ("(", "{") and (
                BODY_OPTION.fullmatch(last) or last == "@") and any(captured[k + 1:k + 13])):
            if not _stays_local(name, words[1:]):
                ctx.danger(SENDS)
        seen = seen or captured[k]
        if UPLOAD_CALL.search(last):
            ctx.danger(SENDS)
        if c.sep == "(" and after:
            inside = after[0].words
            if (norm_name(last) in READERS or name in READERS or READ_CALL.search(last)) and any(
                    _secret(w, ctx) for w in inside):
                ctx.danger(READS_SECRET)
            if WRITE_CALL.search(last) and any(AUTOSTART_FILE.search(_slashes(w).lower()) for w in inside):
                ctx.danger(TASKS)
            if last.lower().endswith("setenvironmentvariable") and any(
                    re.search(r"(?:^|[,:])(?:user|machine)$", w, re.I) for n in after for w in n.words[-1:]):
                ctx.danger(TASKS)
        if piped and (c.dialect == "ps" and name in READERS or name == "xargs" and any(
                norm_name(w) in READERS for w in words)):
            ctx.danger(READS_SECRET)
        piped = c.sep in ("|", "{") and (piped or name in LISTERS and any(_secret(w, ctx) for w in words[1:]))
        if c.sep == "|" and name in ECHO_LIKE and after and DROPS.search(" ".join(words[1:])) and any(
                norm_name(w) in DB_CLIENTS for w in after[0].words):
            ctx.danger(DESTROYS)


def _loses_work(sub, rest):
    """Whether a git command throws away work that exists only on this computer."""
    end = rest.index("--") if "--" in rest else len(rest)
    paths, options = rest[end + 1:], [a for a in rest[:end] if a.startswith("-")]
    operands = [a for a in rest[:end] if not a.startswith("-")]
    letters = {ch for a in options if not a.startswith("--") for ch in a[1:]}

    def has(letter, *names):
        return letter in letters or any(is_prefix(a, n, 4) for a in options for n in names)

    def moves_branch(letter, takes_value):
        # In `-bBugfix` the B belongs to the value of -b.
        return any(re.match("-[^-%s]*%s" % (takes_value, letter), a) for a in options)
    if sub == "reset":
        return has("", "--hard")
    if sub == "clean":
        return has("f", "--force") and not has("n", "--dry-run")
    if sub == "checkout":
        if has("f", "--force") or paths or moves_branch("B", "b"):
            return True
        new_branch = letters & set("bBt") or has("", "--track", "--orphan")
        return not new_branch and (len(operands) > 1 or any(PATH_LIKE.search(a) for a in operands))
    if sub == "restore":
        return bool(operands or paths) and (has("W", "--worktree") or not has("S", "--staged"))
    if sub == "switch":
        return has("f", "--force", "--discard-changes") or moves_branch("C", "c") or any(
            a.startswith("--force-c") for a in options)
    if sub == "branch":
        return "D" in letters or has("", "--force") or moves_branch("f", "u") or has("d", "--delete") and has("f")
    return sub == "stash" and operands[:1] in (["drop"], ["clear"])


def _git_subcommand(args):
    """Index of the git subcommand, or None."""
    k = 0
    while k < len(args):
        x = args[k].lower()
        if x in ("-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"):
            k += 2  # "-c" is also -C here
        elif x.startswith("-"):
            k += 1
        else:
            return k
    return None


def _git(args, ctx):
    k = _git_subcommand(args)
    options = args[:k]
    if any(a.lower() == "-c" and b.lower().startswith("alias.") for a, b in zip(options, options[1:])):
        ctx.add("ask", "git inline alias definition (-c alias.*)")
    if k is None:
        return
    sub = args[k].lower()
    rest = args[k + 1:]
    if _loses_work(sub, rest):
        ctx.danger("git %s %s" % (sub, LOSES_WORK))
    if sub in ("subtree", "lfs"):
        if any(r.lower() == "push" for r in rest[:2]):
            ctx.add("ask", "git %s push (GitHub write)" % sub)
        return
    if sub == "send-pack":
        ctx.add("ask", "git send-pack (GitHub write)")
        return
    if sub != "push":
        return
    positional, k, after_dd = [], 0, False
    while k < len(rest):
        a = rest[k]
        x = a.lower()
        if after_dd or not x.startswith("-") or x == "-":
            positional.append(a)
        elif x == "--":
            after_dd = True
        elif x in ("--force", "--mirror", "--delete", "--prune") or x.startswith(
                ("--force-with-lease", "--force=")):
            ctx.add("deny", "git push %s%s" % (x.split("=")[0], DENY_SUFFIX))
        elif x in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            k += 1
        elif not x.startswith("--"):
            letters = x[1:]
            if "o" in letters:
                letters, val_follows = letters.split("o", 1)[0], letters.endswith("o")
                if val_follows:
                    k += 1
            if "f" in letters or "d" in letters:
                ctx.add("deny", "git push -%s (force/delete)%s" % (x[1:], DENY_SUFFIX))
        k += 1
    for r in positional[1:]:
        if r.startswith("+"):
            ctx.add("deny", "git push +refspec (force)%s" % DENY_SUFFIX)
        elif r.startswith(":"):
            ctx.add("deny", "git push :refspec (remote branch deletion)%s" % DENY_SUFFIX)
    ctx.add("ask", "git push (GitHub write) needs your approval")


def _gh(args, ctx):
    pos, k = [], 0
    while k < len(args):
        x = args[k].lower()
        if x in ("-r", "--repo", "--hostname"):
            k += 2
            continue
        if not x.startswith("-"):
            pos.append(args[k])
        k += 1
    if not pos:
        return
    group = pos[0].lower()
    if group == "api":
        api_args = args[args.index(pos[0]) + 1:]
        return _gh_api(api_args, ctx)
    if group in ("config", "auth", "help", "completion", "browse", "status", "search"):
        return
    if len(pos) < 2:
        return
    sub = pos[1].lower()
    check = sub
    if group == "repo" and sub in ("deploy-key", "autolink") and len(pos) > 2:
        check = pos[2].lower()
    if group == "repo" and sub == "set-default":
        return
    tokens = set(check.split("-"))
    if tokens & GH_VERBS or (group == "label" and check == "clone"):
        ctx.danger("gh %s %s (GitHub write) needs your approval" % (group, check), bool(tokens & {"delete", "remove"}))


def _gh_api(args, ctx):
    method, fields, has_input, endpoint, k = None, [], False, None, 0
    while k < len(args):
        a = args[k]
        x = a.lower()
        nxt = args[k + 1] if k + 1 < len(args) else ""
        if x in ("-x", "--method"):
            method, k = nxt.upper(), k + 2
            continue
        if x.startswith("--method="):
            method = a.split("=", 1)[1].upper()
        elif a.startswith("-X") and len(a) > 2:
            method = a[2:].upper()
        elif x in ("-f", "--field", "--raw-field"):
            fields.append(nxt)
            k += 2
            continue
        elif x.startswith(("--field=", "--raw-field=")):
            fields.append(a.split("=", 1)[1])
        elif x.startswith("-f") and not x.startswith("--") and len(a) > 2:
            fields.append(a[2:])
        elif x == "--input" or x.startswith("--input="):
            has_input = True
            if x == "--input":
                k += 2
                continue
        elif x in ("-h", "--header", "-q", "--jq", "-t", "--template", "--cache",
                   "--hostname", "-p", "--preview"):
            k += 2
            continue
        elif not x.startswith("-") and endpoint is None:
            endpoint = x
        k += 1
    if method is not None:
        if method not in ("GET", "HEAD"):
            ctx.danger("gh api -X %s (GitHub write) needs your approval" % method, method == "DELETE")
        return
    if has_input:
        ctx.add("ask", "gh api --input (implicit POST) needs your approval")
    elif fields:
        if endpoint == "graphql":
            if any("mutation" in f.lower() or "=@" in f for f in fields):
                ctx.danger("gh api graphql mutation (GitHub write) needs your approval",
                           any("delete" in f.lower() for f in fields))
        else:
            ctx.add("ask", "gh api with fields (implicit POST) needs your approval")


def _http(name, raw0, args, dialect, ctx):
    if not any(h in a.lower() for a in args for h in GITHUB_HOSTS):
        return
    ps_style = name != "curl" or (dialect == "ps" and not raw0.lower().endswith(".exe"))
    curl_style = name == "curl"
    method, data, k = None, False, 0
    while k < len(args):
        a = args[k]
        x = a.lower()
        nxt = args[k + 1] if k + 1 < len(args) else ""
        if ps_style and x.startswith("-") and not x.startswith("--"):
            pname, _, pval = x.partition(":")
            if is_prefix(pname, "-method", 3):
                method = (pval or nxt).upper()
                k += 1 if pval else 2
                continue
            if any(is_prefix(pname, f, 3) for f in ("-body", "-infile", "-form")):
                data = True
                k += 1 if pval else 2
                continue
        if curl_style:
            if a in ("-X", "--request"):
                method, k = nxt.upper(), k + 2
                continue
            if a.startswith("--request="):
                method = a.split("=", 1)[1].upper()
            elif a.startswith(("--data", "--json", "--form", "--upload-file")):
                data = True
            elif re.match(r"^-[A-Za-z]+$", a):
                letters = a[1:]
                if "X" in letters:
                    tail = letters.split("X", 1)[1]
                    method = (tail or nxt).upper()
                    if not tail:
                        k += 1
                if set(letters) & set("dFT"):
                    data = True
            elif a.startswith("-X") and len(a) > 2:
                method = a[2:].upper()
        k += 1
    if method is not None:
        if method not in ("GET", "HEAD", "OPTIONS"):
            ctx.danger("%s %s to GitHub API (GitHub write) needs your approval" % (name, method), method == "DELETE")
        return
    if data:
        ctx.add("ask", "%s with body to GitHub API (implicit write) needs your approval" % name)


def _delete(name, args, ctx):
    cmd_style = name in ("del", "erase", "rd", "rmdir")
    recursive, targets, k, after_dd = False, [], 0, False
    while k < len(args):
        a = args[k]
        x = a.lower()
        if after_dd:
            targets.append(a)
        elif x == "--":
            after_dd = True
        elif cmd_style and re.match(r"^/[a-z](:.*)?$", x):
            if x == "/s":
                recursive = True
        elif x.startswith("-") and len(x) > 1:
            pname, _, pval = x.partition(":")
            if x == "--recursive" or is_prefix(pname, "-recurse", 2):
                recursive = True
            elif re.match(r"^-[a-z]{1,4}$", x) and "r" in x and set(x[1:]) <= set("rfivd"):
                recursive = True
            elif pname in ("-path", "-literalpath", "-lp", "-pspath") or is_prefix(
                    pname, "-literalpath", 3) or is_prefix(pname, "-path", 3):
                if pval:
                    targets.append(a.split(":", 1)[1])
                elif k + 1 < len(args):
                    targets.append(args[k + 1])
                    k += 1
            elif any(is_prefix(pname, f, 3) for f in ("-filter", "-include", "-exclude",
                                                       "-credential", "-stream")):
                k += 1
        else:
            targets.append(a)
        k += 1
    if not recursive:
        return
    if not targets:
        ctx.danger("recursive delete (%s) of unknown target needs your approval" % name)
        return
    for t in targets:
        for part in (t.split(",") if "," in t else [t]):
            # Over the budget only what needs no current folder and no glob matching is still checked.
            full = _spend(ctx, (40 + len(part)) * (40 if re.search(r"[*?\[]", part) else 1) + len(ctx.cwd or ""))
            p = norm_path(part, ctx.cwd if full else None)
            if p is not None and protected_hit(p, full):
                ctx.add("deny", "recursive delete of protected path %s%s" % (part, DENY_SUFFIX))
            else:
                ctx.danger("recursive delete (%s %s) needs your approval" % (name, part))


MCP_SUBSTR = ("create", "update", "merge", "push", "delete", "add", "fork", "close",
              "comment", "edit", "submit")
MCP_TOKENS = {"write", "rerun", "cancel", "dispatch", "assign", "dismiss", "remove",
              "star", "unstar", "reopen", "lock", "unlock", "transfer", "upload", "rename",
              "set", "mark", "manage", "trigger", "archive", "approve"}


def _mcp(tool_name, ctx):
    tn = tool_name.lower()
    if not tn.startswith("mcp__") or "__" not in tn[5:]:
        return
    server, action = tn[5:].rsplit("__", 1)
    if "github" not in server:
        return
    raw_action = tool_name.rsplit("__", 1)[1]
    tokens = {t.lower() for t in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", raw_action)}
    if any(s in action for s in MCP_SUBSTR) or tokens & MCP_TOKENS:
        ctx.danger("GitHub MCP write tool %s needs your approval" % raw_action, "delete" in action or "remove" in tokens)


def _file_tool(tool_input, ctx):
    p = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(p, str) or not p:
        raise ValueError("missing file path")
    n = norm_path(p, None) or _np(p)
    parts = n.split("/")
    home = _np(HOME)
    if parts[-1] in ("settings.json", "settings.local.json") and ".claude" in parts[:-1]:
        ctx.danger("edit of Claude Code settings file needs your approval")
    elif n == home + "/.claude/claude.md":
        ctx.danger("edit of global CLAUDE.md needs your approval")
    elif "/.claude/hooks/" in n or n.startswith(_np(HOOKS_DIR) + "/"):
        ctx.danger("edit in a hooks directory needs your approval")
    elif n.startswith(_np(GUARD_DIR) + "/"):
        ctx.danger("edit of the GitHub guard's own files needs your approval")
    elif "/.github/workflows/" in n:
        ctx.danger("edit of a GitHub workflow file needs your approval")
    elif PERSISTENT.search(n):
        ctx.danger("edit of an agent, skill, command, MCP server list or this stack's own files, "
                   "which later sessions load, needs your approval")
    elif parts[-1].partition(":")[0] in INSTRUCTION_NAMES or "/.claude/rules/" in "/" + n:
        ctx.danger("edit of %s, needs your approval" % INSTRUCTION_FILE)
    elif "/.git/hooks/" in "/" + n:
        ctx.danger("edit of %s, needs your approval" % GIT_HOOK)


def _check_command(cmd, dialect, ctx, cwd):
    """Collects the findings of both readings of a backslash, so the stricter one decides."""
    Parser.drops_backslash = Parser.kept_backslash = False
    check_script(cmd, dialect, ctx, 0)
    if Parser.kept_backslash and not any(d == "deny" for d, _ in ctx.findings):
        second = Ctx(cwd)
        Parser.drops_backslash = True
        try:
            check_script(cmd, dialect, second, 0)
        finally:
            Parser.drops_backslash = False
        ctx.findings += second.findings


def decide(payload):
    """Return (decision or None, reason). Raises on malformed payload."""
    if not isinstance(payload, dict):
        raise ValueError("payload is not an object")
    tool_name = payload.get("tool_name")
    if not isinstance(tool_name, str):
        raise ValueError("tool_name missing")
    ti = payload.get("tool_input")
    if ti is None:
        ti = {}
    if not isinstance(ti, dict):
        raise ValueError("tool_input is not an object")
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    ctx = Ctx(cwd)
    if tool_name in ("Bash", "PowerShell", "Monitor"):
        cmd = ti.get("command")
        if not isinstance(cmd, str):
            raise ValueError("command missing")
        if len(cmd) > MAX_COMMAND:
            return "ask", DANGER + "command too large to inspect"
        _check_command(cmd, "ps" if tool_name == "PowerShell" else "bash", ctx, cwd)
    elif tool_name in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
        _file_tool(ti, ctx)
    elif tool_name.lower().startswith("mcp__"):
        _mcp(tool_name, ctx)
    blocks = [r for d, r in ctx.findings if d == "deny"]
    if blocks:
        return "deny", blocks[0]
    marked = next((r for _, r in ctx.findings if r.startswith(DANGER)), "")
    plain = next((r for _, r in ctx.findings if not r.startswith(DANGER)), "")
    return ("ask", "; also: ".join(filter(None, (marked, plain)))) if ctx.findings else (None, "")


def evaluate(payload):
    """decide() that never raises: errors become an "ask" decision."""
    try:
        return decide(payload)
    except Exception as e:
        return "ask", DANGER + "guard error (%s)" % type(e).__name__


def emit(decision, reason, guard="GitHub guard: "):
    mark = DANGER if reason.startswith(DANGER) else ""
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                  "permissionDecision": decision,
                                  "permissionDecisionReason": mark + guard + reason[len(mark):]}}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))  # escapes keep the mark intact in any console encoding
    sys.stdout.flush()


def main():
    try:
        if sys.stdin is None or sys.stdin.isatty():
            raise ValueError("no stdin")
        raw = sys.stdin.buffer.read(MAX_STDIN + 1)
        if len(raw) > MAX_STDIN:
            raise ValueError("stdin too large")
        payload = json.loads(raw.decode("utf-8"))
        ev = payload.get("hook_event_name") if isinstance(payload, dict) else None
        if ev is not None and ev != "PreToolUse":
            return 0
        decision, reason = evaluate(payload)
    except Exception as e:  # never crash, never silently allow
        decision, reason = "ask", DANGER + "guard error (%s)" % type(e).__name__
    if decision:
        try:
            emit(decision, reason)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
