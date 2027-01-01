"""Register an Apple Terminal tab for the lifetime of its agent process."""

import os
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from relay import LABELS, LOCAL, TTY, save


def main(argv, base=LOCAL):
    if not argv or argv[0] not in LABELS or os.environ.get("TERM_PROGRAM") != "Apple_Terminal":
        print("From Apple Terminal, use agent.py codex | claude | opencode [args]", file=sys.stderr)
        return 1
    tty = os.ttyname(sys.stdin.fileno())
    if not TTY.fullmatch(tty):
        return 1
    record = base / "sessions" / f"{os.getpid()}.json"
    child = subprocess.Popen(argv)
    # The CLI receives foreground terminal interrupts. Keep the registration
    # when Ctrl+C cancels just one prompt.
    signal.signal(signal.SIGINT, lambda *_: None)
    try:
        save(
            record,
            {
                "command": argv[0],
                "tty": tty,
                "pid": child.pid,
                "project": Path(os.environ.get("INIT_CWD") or os.getcwd()).name,
            },
        )
        code = child.wait()
        return code if code >= 0 else 1
    finally:
        record.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except OSError:
        print("Unable to register or start this terminal agent.", file=sys.stderr)
        sys.exit(1)
