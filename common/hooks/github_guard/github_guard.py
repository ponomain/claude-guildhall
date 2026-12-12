"""Claude Code PreToolUse guard: GitHub writes and destructive deletes.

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
import sys

MAX_DEPTH = 8
MAX_STDIN = 2 * 1024 * 1024
MAX_COMMAND = 300_000

GUARD_DIR = os.path.dirname(os.path.abspath(__file__))
HOOKS_DIR = os.path.dirname(GUARD_DIR)
HOME = os.path.expanduser("~")
# Optional extra roots that recursive deletes must never target, in addition to
# the drive roots, the user home and ~/.claude, e.g. [r"<WORKSPACE_ROOT>"].
EXTRA_PROTECTED = []

DENY_SUFFIX = "; hard-blocked, run it yourself in a terminal if intended"


class ParseError(Exception):
    pass


class DepthError(Exception):
    pass


# --------------------------------------------------------------------------
# Shell-ish parser (bash / PowerShell / cmd). Produces simple commands.
# --------------------------------------------------------------------------

class Cmd:
    __slots__ = ("words", "redirs", "sep", "dialect")

    def __init__(self, words, redirs, sep, dialect):
        self.words, self.redirs, self.sep, self.dialect = words, redirs, sep, dialect


SHELLS_BASH = {"bash", "sh", "zsh", "dash", "ksh", "git-bash"}
SHELLS_PS = {"powershell", "pwsh", "powershell_ise"}
STDIN_SHELLS = SHELLS_BASH | SHELLS_PS | {"cmd", "iex", "invoke-expression"}
ECHO_LIKE = {"echo", "printf", "write-output", "write", "write-host"}


class Parser:
    def __init__(self, text, dialect, out, depth):
        if depth > MAX_DEPTH:
            raise DepthError()
        self.s, self.n, self.d, self.out, self.depth = text, len(text), dialect, out, depth
        self.notes = []  # (decision, reason) found during parsing

    def sub(self, text, dialect):
        p = Parser(text, dialect, self.out, self.depth + 1)
        p.parse(0, None)
        self.notes.extend(p.notes)

    # -- main loop ---------------------------------------------------------
    def parse(self, i, closer):
        s, n, d = self.s, self.n, self.d
        local = []
        st = {"words": [], "redirs": [], "cur": None, "rp": False}
        heredocs = []
        line_start = 0

        def end_word():
            if st["cur"] is not None:
                w = "".join(st["cur"])
                (st["redirs"] if st["rp"] else st["words"]).append(w)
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
                elif nx == "" or nx.isalnum() or nx in "._-~*":
                    app("\\")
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

    # -- pieces --------------------------------------------------------------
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
            st["rp"] = True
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
        while i < n and s[i] in "<>|":
            i += 1
        if i < n and s[i] == "&":
            i += 1
            j = i
            while j < n and (s[j].isdigit() or s[j] == "-"):
                j += 1
            if j > i:
                return j
        st["rp"] = True
        return i

    def _heredoc_bodies(self, i, heredocs, line_cmds):
        s, n = self.s, self.n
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
            names = {norm_name(c.words[0]) for c in line_cmds if c.words}
            if names & (SHELLS_BASH | SHELLS_PS | {"cmd"}):
                dialect = "ps" if names & SHELLS_PS else "bash"
                self.sub(body, dialect)
            elif not quoted and ("$(" in body or "`" in body):
                p = Parser(body, "bash", self.out, self.depth + 1)
                p._dquote(0, lambda ch: None, None)
                self.notes.extend(p.notes)
        return i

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
                    script = script.replace("\\n", "\n")
                self.sub(script, dialect)
            elif len(up.words) == 1 and not up.redirs:
                self.sub(up.words[0], dialect)
            else:
                self.notes.append(("ask", "pipes unknown content into a shell (%s)" % name))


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
    for a in args:
        if a == "-c" or (a.startswith("-") and not a.startswith("--") and "c" in a[1:]):
            return False
        if not a.startswith("-"):
            return False
    return True


def is_prefix(word, full, minlen):
    return len(word) >= minlen and full.startswith(word)


def norm_name(w):
    w = w.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".com"):
        if w.endswith(ext) and len(w) > len(ext):
            return w[: -len(ext)]
    return w


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------

_HOME_VARS = re.compile(
    r"^(~|\$home|\$\{home\}|\$env:userprofile|\$\{env:userprofile\}|\$env:home|"
    r"%userprofile%|\$userprofile|\$\{userprofile\})(?=/|$)", re.I)


def _np(p):
    p = p.replace("\\", "/")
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


def protected_hit(t):
    """t: normalized path. True if deleting it recursively hits a protected path."""
    while True:
        stripped = re.sub(r"/(\*|\.)$", "", t)
        if stripped == t:
            break
        t = stripped or "/"
    if t == "/" or re.match(r"^[a-z]:/?$", t) or t.endswith(":"):
        return True
    if posixpath.basename(t) == ".git":
        return True
    if any(ch in t for ch in "*?["):
        if fnmatch.fnmatchcase(".git", posixpath.basename(t)):
            return True
        return any(fnmatch.fnmatchcase(p, t) for p in PROTECTED)
    t2 = t.rstrip("/")
    return t2 in PROTECTED or any(p.startswith(t2 + "/") for p in PROTECTED if t2)


# --------------------------------------------------------------------------
# Command analysis
# --------------------------------------------------------------------------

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
SENSITIVE_MARKERS = (".claude/settings", ".claude/hooks", ".claude/claude.md",
                     "github_guard", ".github/workflows/")
GITHUB_HOSTS = ("api.github.com", "uploads.github.com")


class Ctx:
    def __init__(self, cwd):
        self.cwd = norm_path(cwd, None) if cwd else None
        self.findings = []

    def add(self, decision, reason):
        self.findings.append((decision, reason))


def check_script(text, dialect, ctx, depth):
    out = []
    try:
        p = Parser(text, dialect, out, depth)
        p.parse(0, None)
    except DepthError:
        ctx.add("ask", "command nesting too deep to inspect")
        return
    except ParseError as e:
        if re.search(r"git|gh|rm|rd|del|remove-item|ri\b|curl|irm|iwr|invoke-|github|"
                     r"\.claude|push|eval|iex|bash|sh\b|cmd|powershell|pwsh", text, re.I):
            ctx.add("ask", "command could not be parsed (%s)" % e)
        return
    for decision, reason in p.notes:
        ctx.add(decision, reason)
    for c in out:
        analyze(c.words, c.redirs, c.dialect, ctx, depth)


def analyze(words, redirs, dialect, ctx, depth):
    if not words:
        _sensitive(words, redirs, ctx)
        return
    w0 = words[0]
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w0) and dialect != "ps":
        return analyze(words[1:], redirs, dialect, ctx, depth)
    name = norm_name(w0)
    args = words[1:]
    al = [a.lower() for a in args]
    if name in SHELL_KEYWORDS:
        return analyze(args, redirs, dialect, ctx, depth)
    if name == "for" or name == "select":
        return  # loop header; the body is a separate command after ';'/'do'
    if args and args[0] in ("=", "+=", "-=") and dialect == "ps":
        return analyze(args[1:], redirs, dialect, ctx, depth)
    _sensitive(words, redirs, ctx)

    if ("$" in w0 or "%" in w0) and name not in ("$()",):
        if any(a in ("push",) or a in GH_GROUPS for a in al):
            ctx.add("ask", "indirect command name with GitHub-like arguments")
        return

    # ---- wrappers -------------------------------------------------------
    if name in ("sudo", "doas", "nohup", "time", "command", "builtin", "exec", "nice",
                "stdbuf", "env", "xargs", "timeout", "winpty", "call", "caffeinate"):
        k = 0
        valued = {"-u", "-n", "-i", "-l", "-p", "-d", "-e", "-s", "-a", "-g", "-c"} \
            if name in ("xargs", "sudo", "nice", "exec", "env") else set()
        if name == "xargs":
            valued = {"-i", "-n", "-l", "-p", "-d", "-e", "-s", "-a"}
        elif name == "env":
            valued = {"-u", "-c", "-s"}
        elif name == "sudo":
            valued = {"-u", "-g", "-p", "-c", "-h"}
        elif name == "exec":
            valued = {"-a"}
        elif name == "nice":
            valued = {"-n"}
        while k < len(args):
            a = args[k]
            if a.startswith("-"):
                k += 2 if a.lower() in valued else 1
                continue
            if name == "env" and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", a):
                k += 1
                continue
            break
        if name == "timeout" and k < len(args):
            k += 1
        return analyze(args[k:], redirs, dialect, ctx, depth)

    if name == "start" and dialect != "ps":
        k = 0
        while k < len(args) and (args[k].startswith("/") or args[k] == ""):
            k += 1
        return analyze(args[k:], redirs, dialect, ctx, depth)

    if name in ("start-process", "saps") or (name == "start" and dialect == "ps"):
        fp, arglist, k = None, [], 0
        while k < len(args):
            a, x = args[k], al[k]
            if is_prefix(x, "-filepath", 2):
                fp = args[k + 1] if k + 1 < len(args) else None
                k += 2
            elif is_prefix(x, "-argumentlist", 2) or x == "-args":
                if k + 1 < len(args):
                    arglist.append(args[k + 1])
                k += 2
            elif x.startswith("-"):
                k += 2 if x in ("-verb", "-workingdirectory", "-windowstyle", "-credential",
                                "-redirectstandardoutput", "-redirectstandarderror",
                                "-redirectstandardinput") else 1
            else:
                if fp is None:
                    fp = a
                else:
                    arglist.append(a)
                k += 1
        if fp:
            extra = [t for part in arglist for t in re.split(r"[,\s]+", part) if t]
            analyze([fp] + extra, [], dialect, ctx, depth)
        return

    # ---- nested shells --------------------------------------------------
    if name in ("eval",):
        return check_script(" ".join(args), "bash", ctx, depth + 1)
    if name in ("iex", "invoke-expression"):
        parts = [a for a, x in zip(args, al) if not is_prefix(x, "-command", 2)]
        if parts:
            check_script(" ".join(parts), "ps", ctx, depth + 1)
        return
    if name in SHELLS_BASH:
        for k, a in enumerate(args):
            if a == "-c" or (a.startswith("-") and not a.startswith("--") and "c" in a[1:]):
                rest = [x for x in args[k + 1:]]
                if rest:
                    check_script(rest[0], "bash", ctx, depth + 1)
                return
            if not a.startswith("-"):
                return  # script file: out of scope
        return
    if name == "wsl":
        k = 0
        while k < len(args):
            x = al[k]
            if x in ("-e", "--exec"):
                return analyze(args[k + 1:], redirs, "bash", ctx, depth + 1)
            if x == "--":
                return check_script(" ".join(args[k + 1:]), "bash", ctx, depth + 1)
            if x in ("-d", "--distribution", "-u", "--user", "--cd"):
                k += 2
                continue
            if x.startswith("-"):
                k += 1
                continue
            return check_script(" ".join(args[k:]), "bash", ctx, depth + 1)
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
                    ctx.add("ask", "undecodable PowerShell -EncodedCommand")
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
            saved = ctx.cwd
            check_script(" ".join('"%s"' % p if re.search(r"\s", p) else p
                                  for p in parts), "cmd", ctx, depth + 1)
            ctx.cwd = saved
            check_script(" ".join(parts), "cmd", ctx, depth + 1)
        for k, x in enumerate(al):
            if x in ("/c", "/k", "/r"):
                return cj(args[k + 1:])
            if x.startswith(("/c", "/k")) and len(x) > 2 and not x.startswith("/c:"):
                return cj([args[k][2:]] + args[k + 1:])
        return

    # ---- cwd tracking ----------------------------------------------------
    if name in ("cd", "chdir", "pushd", "set-location", "sl", "push-location"):
        targets = [a for a, x in zip(args, al)
                   if (x == "-" or not x.startswith("-")) and x not in ("/d",)]
        if not targets:
            ctx.cwd = _np(HOME)
        elif targets[0] == "-":
            ctx.cwd = None
        else:
            ctx.cwd = norm_path(targets[0], ctx.cwd)
        return

    # ---- rules -----------------------------------------------------------
    if name == "git":
        return _git(args, ctx)
    if name == "gh":
        return _gh(args, ctx)
    if name in ("curl", "invoke-restmethod", "irm", "invoke-webrequest", "iwr", "wget"):
        return _http(name, w0, args, dialect, ctx)
    if name in ("rm", "remove-item", "ri", "del", "erase", "rd", "rmdir"):
        return _delete(name, args, ctx)


def _sensitive(words, redirs, ctx):
    def hit(w):
        lw = w.replace("\\", "/").lower()
        return any(m in lw for m in SENSITIVE_MARKERS)
    if any(hit(r) for r in redirs):
        ctx.add("ask", "shell redirect writes to Claude settings/hooks/guard/workflow file")
        return
    if words and norm_name(words[0]) not in READONLY_CMDS and any(hit(w) for w in words):
        ctx.add("ask", "shell command touches Claude settings/hooks/guard/workflow file")


def _git(args, ctx):
    k, sub = 0, None
    while k < len(args):
        a, x = args[k], args[k].lower()
        if x == "-c":  # -c and -C (lowercased)
            if k + 1 < len(args) and args[k + 1].lower().startswith("alias."):
                ctx.add("ask", "git inline alias definition (-c alias.*)")
            k += 2
            continue
        if x in ("--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"):
            k += 2
            continue
        if x.startswith("-"):
            k += 1
            continue
        sub = x
        break
    if sub is None:
        return
    rest = args[k + 1:]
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
        ctx.add("ask", "gh %s %s (GitHub write) needs your approval" % (group, check))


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
            ctx.add("ask", "gh api -X %s (GitHub write) needs your approval" % method)
        return
    if has_input:
        ctx.add("ask", "gh api --input (implicit POST) needs your approval")
    elif fields:
        if endpoint == "graphql":
            if any("mutation" in f.lower() or "=@" in f for f in fields):
                ctx.add("ask", "gh api graphql mutation (GitHub write) needs your approval")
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
            ctx.add("ask", "%s %s to GitHub API (GitHub write) needs your approval" % (name, method))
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
        ctx.add("ask", "recursive delete (%s) of unknown target needs your approval" % name)
        return
    for t in targets:
        for part in (t.split(",") if "," in t else [t]):
            p = norm_path(part, ctx.cwd)
            if p is not None and protected_hit(p):
                ctx.add("deny", "recursive delete of protected path %s%s" % (part, DENY_SUFFIX))
            else:
                ctx.add("ask", "recursive delete (%s %s) needs your approval" % (name, part))


# --------------------------------------------------------------------------
# Non-shell tools
# --------------------------------------------------------------------------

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
        ctx.add("ask", "GitHub MCP write tool %s needs your approval" % raw_action)


def _file_tool(tool_input, ctx):
    p = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(p, str) or not p:
        raise ValueError("missing file path")
    n = norm_path(p, None) or p.replace("\\", "/").lower()
    parts = n.split("/")
    home = _np(HOME)
    if parts[-1] in ("settings.json", "settings.local.json") and ".claude" in parts[:-1]:
        ctx.add("ask", "edit of Claude Code settings file needs your approval")
    elif n == home + "/.claude/claude.md":
        ctx.add("ask", "edit of global CLAUDE.md needs your approval")
    elif "/.claude/hooks/" in n or n.startswith(_np(HOOKS_DIR) + "/"):
        ctx.add("ask", "edit in a hooks directory needs your approval")
    elif n.startswith(_np(GUARD_DIR) + "/"):
        ctx.add("ask", "edit of the GitHub guard's own files needs your approval")
    elif "/.github/workflows/" in n:
        ctx.add("ask", "edit of a GitHub workflow file needs your approval")


# --------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------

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
            return "ask", "command too large to inspect"
        check_script(cmd, "ps" if tool_name == "PowerShell" else "bash", ctx, 0)
    elif tool_name in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
        _file_tool(ti, ctx)
    elif tool_name.lower().startswith("mcp__"):
        _mcp(tool_name, ctx)
    for want in ("deny", "ask"):
        for d, r in ctx.findings:
            if d == want:
                return d, r
    return None, ""


def evaluate(payload):
    """decide() that never raises: errors become an "ask" decision."""
    try:
        return decide(payload)
    except Exception as e:
        return "ask", "guard error (%s)" % type(e).__name__


def emit(decision, reason):
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                  "permissionDecision": decision,
                                  "permissionDecisionReason": "GitHub guard: " + reason}}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))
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
        decision, reason = "ask", "guard error (%s)" % type(e).__name__
    if decision:
        try:
            emit(decision, reason)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
