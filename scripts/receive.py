#!/usr/bin/env python3
"""The first thing a receiver runs: receive.py PAGE

What the user said after the page was written comes first and counts more than the page. Then: what went wrong in the window before and what to do instead, taken live from the ledger · whether a newer page took over ·
whether the finish line is crossed already · whether the page and what it rests on were ever committed, and which rows of the state still hold.
A row the page shows and the state file has lost is RED like any other.
Last line: ALL GREEN, NOTHING RAN, NOTHING CHECKED or RED. Exit 0 only when it is green, nothing came after the page and work is left."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lessons
import lint_handoff
import state


def loose(paths):
    out = []
    for p in paths:
        r = state.git(os.path.dirname(p), "status", "--short", "--", p) if state.in_git(os.path.dirname(p)) else None
        if not r or r.returncode or r.stdout.strip():
            out.append(f"{p} — " + ("not in git" if not r or r.returncode else "not committed, or changed since"))
    return out


def short(t, n=220):
    return t if len(t) <= n else t[:n].rstrip() + " …"


def main():
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        print(__doc__)
        return 2
    page = os.path.abspath(sys.argv[1])
    text = Path(page).read_text(encoding="utf-8")
    f = lint_handoff.fields(text)
    get = lambda k: lint_handoff.place(f, k)
    new, record = [], get("SESSION_RECORD")
    if os.path.isfile(record):
        try:
            new = lint_handoff.later(text, record)
        except (OSError, ValueError) as exc:
            print("UNKNOWN whether the user said anything after this page:", exc)
        else:
            print(f"AFTER THIS PAGE WAS WRITTEN THE USER SAID {len(new)} THING(S)." + (" They count more than the page:" if new else ""))
            for at, t in new:
                print(f"── {at}\n{t}")
    else:
        print("UNKNOWN whether the user said anything after this page: its record is not here:", record)
    ledger, window = lint_handoff.ledger_of(f.get("LESSON_LEDGER", ""))
    try:
        wrong = [r for r in lessons.live(lessons.load(ledger)) if r["window"] == window and r["found_by"] != lessons.CLIMB] if os.path.isfile(ledger) else []
    except (OSError, ValueError) as exc:
        wrong = print("LESSON_LEDGER cannot be read:", exc) or []
    if wrong:
        print(f"WHAT WENT WRONG IN THE WINDOW BEFORE, {len(wrong)}. Where the same comes up, do the other thing:")
        for r in wrong:
            print(f"- {short(r['what'])} ⇒ {short(r['when_do'])}")
    taken = [str(p) for p in sorted(Path(page).parent.glob("*.md")) if str(p) != page and page in lint_handoff.fields(p.read_text(encoding="utf-8", errors="replace")).get("PREDECESSOR_HANDOFF_ID", "")]
    if taken:
        print("A NEWER PAGE TOOK OVER:", " · ".join(taken))
    done = lint_handoff.crossed(f)
    if done:
        print(f"DONE_WHEN {done}. Either the work is finished or this line does not measure it: look at the result itself, against LOOKS_RIGHT_BUT_WRONG_IF, before anything else")
    for l in loose([p for p in (page, get("LINE_STATE")) if os.path.isfile(p)]):
        print("LOOSE", l)
    print()
    return state.report(get("LINE_STATE"), more=lint_handoff.lost(text, get("LINE_STATE")), window=window) or bool(new or taken or done)


if __name__ == "__main__":
    sys.exit(main())
