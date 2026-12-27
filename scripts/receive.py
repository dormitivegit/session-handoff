#!/usr/bin/env python3
"""The first thing a receiver runs: receive.py PAGE

What the user said after the page was written comes first and counts more than the page. Then: whether a newer page took over, whether
the page and what it rests on were ever committed, and which rows of the state still hold.
A row the page shows and the state file has lost, or words of the user that the record does not have, are RED like any other.
Last line: ALL GREEN, NOTHING RAN, NOTHING CHECKED or RED. Exit 0 only when it is green and nothing came after the page."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_handoff
import state


def loose(paths):
    out = []
    for p in paths:
        r = state.git(os.path.dirname(p), "status", "--short", "--", p) if state.in_git(os.path.dirname(p)) else None
        if not r or r.returncode or r.stdout.strip():
            out.append(f"{p} — " + ("not in git" if not r or r.returncode else "not committed, or changed since"))
    return out


def main():
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        print(__doc__)
        return 2
    page = os.path.abspath(sys.argv[1])
    text = Path(page).read_text(encoding="utf-8")
    f = lint_handoff.fields(text)
    get = lambda k: lint_handoff.place(f, k)
    new, odd, record = [], [], get("SESSION_RECORD")
    if os.path.isfile(record):
        try:
            new, odd = lint_handoff.matched(text, record)
        except ValueError as exc:
            print("UNKNOWN whether the user said anything after this page:", exc)
        print(f"AFTER THIS PAGE WAS WRITTEN THE USER SAID {len(new)} THING(S)." + (" They count more than the page:" if new else ""))
        for at, t in new:
            print(f"── {at}\n{t}")
    else:
        print("UNKNOWN whether the user said anything after this page: its record is not here:", record)
    taken = [str(p) for p in sorted(Path(page).parent.glob("*.md")) if str(p) != page and page in lint_handoff.fields(p.read_text(encoding="utf-8", errors="replace")).get("PREDECESSOR_HANDOFF_ID", "")]
    if taken:
        print("A NEWER PAGE TOOK OVER:", " · ".join(taken))
    for l in loose([p for p in (page, get("LINE_STATE")) if os.path.isfile(p)]):
        print("LOOSE", l)
    print()
    return state.report(get("LINE_STATE"), more=lint_handoff.changed(text, odd, get("LINE_STATE")), window=lint_handoff.ledger_of(f.get("LESSON_LEDGER", ""))[1]) or bool(new or taken)


if __name__ == "__main__":
    sys.exit(main())
