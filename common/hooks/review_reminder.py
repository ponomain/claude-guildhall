"""SessionStart hook: at most once a week, remind the user that /retro-review or /token-review is due.

Hook mode (no arguments, hook JSON on stdin) prints one `systemMessage` or nothing.
CLI: `off` | `on` | `status`. What it reads and writes: docs/install-common.md, step 4.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `python -I script.py` does not add the script dir

import agent_stack_common as common  # noqa: E402

DUE_AFTER = timedelta(days=7)  # both the review age that makes a command due and the reminder interval
OFF_NAME = "review-reminder.off"
STATE_NAME = "review-reminder.json"
RETRO_MARKS = "reviewed.json"  # == retro_digest.MARKS_NAME
TOKEN_STATE = ("usage", "advice", "state.json")  # == token_digest.default_out() / STATE_NAME
MAX_STDIN = 1_000_000
USAGE = "usage: review_reminder.py [off | on | status]"


def _ts(value) -> datetime | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo is not None else t.astimezone()


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None


def last_reviews(dd: Path) -> dict[str, datetime | None]:
    """Last review per command; None = never or unreadable. /token-review counts only when token
    accounting is installed, i.e. its `usage` folder exists."""
    marks = _read_json(dd / RETRO_MARKS)
    times = [t for t in map(_ts, marks.values()) if t] if isinstance(marks, dict) else []
    out = {"/retro-review": max(times, default=None)}
    if (dd / "usage").is_dir():
        state = _read_json(dd.joinpath(*TOKEN_STATE))
        out["/token-review"] = _ts(state.get("mark")) if isinstance(state, dict) else None
    return out


def last_reminder(dd: Path) -> datetime | None:
    state = _read_json(dd / STATE_NAME)
    return _ts(state.get("last")) if isinstance(state, dict) else None


def message(due: dict[str, datetime | None]) -> str:
    items = ", ".join(f"{cmd} (last: {t.astimezone():%Y-%m-%d})" if t else f"{cmd} (last: never)"
                      for cmd, t in due.items())
    return (f"Review reminder: {items} - not run for {DUE_AFTER.days} days or more. "
            f"To turn this weekly reminder off, run: \"{sys.executable}\" -I \"{Path(__file__).resolve()}\" off")


def _write_state(dd: Path, now: datetime) -> None:
    path = dd / STATE_NAME
    common.check_no_reparse(path, dd)
    dd.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".review-reminder-", suffix=".tmp", dir=dd)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"last": now.isoformat(timespec="seconds")}, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run_hook() -> None:
    if sys.stdin is None or sys.stdin.isatty():
        return
    raw = sys.stdin.buffer.read(MAX_STDIN + 1)
    if len(raw) > MAX_STDIN:
        return
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, dict) or payload.get("source") != "startup":
        return
    dd = common.data_dir()
    if (dd / OFF_NAME).exists():
        return
    now = datetime.now(timezone.utc)
    prev = last_reminder(dd)
    if prev is not None and timedelta(0) <= now - prev < DUE_AFTER:
        return
    due = {cmd: t for cmd, t in last_reviews(dd).items() if t is None or now - t >= DUE_AFTER}
    if not due:
        return
    sys.stdout.buffer.write(json.dumps({"systemMessage": message(due)}, ensure_ascii=True).encode("ascii"))
    sys.stdout.flush()
    _write_state(dd, now)  # only after the message is out: a failed print reminds again next session


def run_cli(arg: str) -> int:
    dd = common.data_dir()
    flag = dd / OFF_NAME
    if arg == "off":
        common.check_no_reparse(flag, dd)
        dd.mkdir(parents=True, exist_ok=True)
        flag.touch()
    elif arg == "on":
        flag.unlink(missing_ok=True)
    elif arg != "status":
        print(USAGE, file=sys.stderr)
        return 2
    prev = last_reminder(dd)
    print(f"review reminder: {'off' if flag.exists() else 'on'}; "
          f"last reminder: {f'{prev.astimezone():%Y-%m-%d %H:%M}' if prev else 'never'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        if len(argv) > 1:
            print(USAGE, file=sys.stderr)
            return 2
        try:
            return run_cli(argv[0])
        except OSError as exc:
            print(f"error: {type(exc).__name__}", file=sys.stderr)
            return 1
    # Fail-open: any error in hook mode means no output and exit 0, so a bug never blocks or clutters a session.
    try:
        run_hook()
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
