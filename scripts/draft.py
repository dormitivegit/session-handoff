#!/usr/bin/env python3
"""Draft a handoff page. A machine fills in what a machine can know; what needs judgement is left as <FILL: ...>, which lint refuses.

  draft.py --predecessor OLD.md --out NEW.md [--state LINE_STATE.tsv] [--ledger LESSONS.tsv] [--session RECORD.jsonl]
  draft.py --first --out NEW.md --state LINE_STATE.tsv --ledger LESSONS.tsv        a line's first handoff

Filled in: where this window's full record is · every time the user spoke, waiting for one judgement each · the open rows of the
line's state file · the error classes most likely to return · the files this window wrote and whether they are committed.
A predecessor older than the state file is imported once (give --state and --ledger): the whole trail behind it is read, what each
handoff closed is kept with that handoff as its source, and what is unclear comes out as an open row.
Never overwrites a file. The record is Claude Code's own file of this session. It is found by itself; --session or HANDOFF_SESSION_RECORD names another."""
import argparse
import hashlib
import os
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lessons
import lint_handoff
import record as records
import state

OPENING = """/goal Take over from this handoff and finish it: {page}
Done means one of these, shown in this conversation: (1) the DONE_WHEN command was run here and passed, its output is quoted, and LOOKS_RIGHT_BUT_WRONG_IF is answered point by point; (2) everything still open needs the user (permission, deletion, publishing, payment, sudo), each with what is missing, what you recommend and what it costs, and all work that does not depend on it is finished; (3) STOP_IF happened, or 40 turns are used. A report, a plan or a question that blocks nothing is not done.
The last reply has to pass too: its first sentence answers what the user asked; whatever the user must decide comes with a recommendation, the gain and the cost; nothing is asked that could be looked up; every "none", "all" or "done" says where you looked.
Read it whole, then run its CHECK line before anything else. It shows what the user said after the page was written, which counts more than the page, and calls RED what is no longer true.
Everything else that was said is in SESSION_RECORD: python3 {here}/record.py find SESSION_RECORD "words" (or said, around); never open it whole.
Before the first edit write three lines: the goal in the user's own words · what you do first and what that leaves out of the goal · which error below could happen here and what you do instead.
Then do CLEARED_FIRST_ACTION. When you are corrected, proved wrong, or a check fails, record it at once with python3 {here}/lessons.py add {ledger} and use the replacement the next time it comes up.
Three tries at one spot with nothing new: stop, restate the problem, change the approach."""




def file_state(paths):
    def git(cwd, *args):
        r = state.git(cwd, *args)
        return r.stdout.strip() if r.returncode == 0 else ""
    out = []
    for p in paths:
        root = git(os.path.dirname(p), "rev-parse", "--show-toplevel") if os.path.exists(p) else ""
        rel = os.path.relpath(os.path.realpath(p), os.path.realpath(root)) if root else ""
        dirty = root and git(root, "status", "--short", "--", rel)
        last = root and git(root, "log", "-1", "--format=%h", "--", rel)
        out.append(f"- {p} — " + ("gone from disk" if not os.path.exists(p) else "not in git" if not root else "NOT COMMITTED" if dirty else "commit " + last if last else "ignored by git"))
    return out


def rows_for(pred, path, window):
    with state.locked(path):
        rows = state.load(path)
        if os.path.exists(path) or not pred:
            return rows
        import import_old
        old, read = import_old.rows_of(pred)
        for kind, text, source in old:
            state.add(rows, kind, text, window, source=str(source))
        state.save(path, rows)
    n = {k: sum(r["kind"] == k for r in rows) for k in state.KINDS}
    print(f"IMPORTED {len(rows)} rows from {read} handoffs into {path}: " + " · ".join(f"{k} {v}" for k, v in n.items()))
    print("Still yours: the want rows, a check for every fact that can have one, and closing what is finished")
    return rows


def slot(s):
    return f"<FILL: {s}>"


def build(page, pred, state_path, ledger, record):
    said, wrote, left, _ = records.read_session(record) if record else ([], [], {}, [])
    window = Path(record).stem[:8] if record else "unknown"
    rows = rows_for(pred, state_path, window)
    if not os.path.exists(ledger):
        state.put(ledger, "\t".join(lessons.COLS) + "\n")
    ranked = lessons.rank(lessons.load(ledger))
    here = Path(__file__).resolve().parent
    kernel = [
        ("WORKSTREAM_OR_PROJECT", slot("the goal in the user's own words, and why it matters")),
        ("CURRENT_POSITION", slot("where the work stands, one line · how far the best this route can give is from the user's own number: measured, or NOT MEASURED · what has run on the real thing, what only on an imitation")),
        ("CURRENT_AUTHORITATIVE_STATE_OR_SOT", slot("path of the source that decides")),
        ("CHECK", shlex.join(["python3", "-B", str(here / "receive.py"), str(page)])),
        ("CLEARED_FIRST_ACTION", slot("one action that can visibly fail, and why this one serves the goal")),
        ("READ_FIRST", slot("each file, and what to take from it")),
        ("DONE_WHEN", slot("one `command` that fails now and passes when the work is done, or USER: what the user will see")),
        ("LOOKS_RIGHT_BUT_WRONG_IF", slot("how this could pass while the result is wrong")),
        ("STOP_IF", slot("what ends it early")),
        ("RECEIVER_MODE", slot("EXECUTE_FIRST_ACTION or AWAIT_USER_DECISION")),
        ("NEXT_GATE", slot("the next decision that is not yours")),
        ("NEXT_GATE_AUTHORIZATION", slot("AUTHORIZED, NOT_AUTHORIZED or USER_DECISION_REQUIRED")),
        ("FINAL_AUTHORITY", slot("who decides")),
        ("SESSION_RECORD", record or slot("where this window's full record is")),
        ("LINE_STATE", state_path), ("LESSON_LEDGER", f"{ledger} window={window}"),
        ("PREDECESSOR_HANDOFF_ID", str(pred) if pred else "NONE"),
        ("PREDECESSOR_SHA256", hashlib.sha256(pred.read_bytes()).hexdigest() if pred else "NONE"),
        ("VERIFIED", slot("path of the reviewer's report · planted n · found n · findings n, or NOT_APPLICABLE: why there was nothing to run")),
        ("COLD_READ", slot("READER who · CRITICAL_BEFORE n · CRITICAL_AFTER n · REMAINING none or what"))]
    spoke = [f"- {at} 「{records.quote(t)}」 → {slot('decision, missing or nothing')}" for at, t in said]
    text = "\n".join([
        f"# {slot('line, date, what this window changed')}", "", "```text", *(f"{k}={v}" for k, v in kernel), "```", "",
        "## Why", "", slot("only what no file or record says in a minute: why the route changed · what was tried and dropped, and the reason · what the next window would wrongly believe · what this may have cost or broken"), "",
        "## Why the user had to speak", "", "`decision` S4 or a file: what holds it now · `missing` and the class of this window's ledger row that supplies it, so that it need not be said again · `nothing:` and why.", "", *(spoke or ["nothing typed in this window" if record else "UNKNOWN: this window's record could not be read. Name it with --session, or write down what he said"]), "",
        "## State of the line", "", "A shortened row whole: `" + shlex.join(["python3", str(here / "state.py"), "show", state_path]) + " ID`", "", state.block(rows, window), "",
        "## Files this window wrote", "", *(file_state(wrote) or ["none recorded"]), slot("files written by commands or by helpers: the record does not list them"), "",
        "## Opening for the receiver", "", "The user pastes the block as it is. `/goal` keeps the window going until a second model sees one of the three endings; take that word off the page when RECEIVER_MODE is AWAIT_USER_DECISION.", "", "```text", OPENING.format(page=page, here=here, ledger=ledger),
        *([""] + [f"{n}. {c} · {len(v)}x · {now['when_do']}" for n, (c, now, v) in enumerate(ranked, 1)] if ranked else []), "```", ""])
    return text, {"times the user spoke": len(said), "files": len(wrote), "rows shown": sum(not r["closed"] for r in rows), "bytes of state": len(state.block(rows, window).encode()), "open slots": text.count("<FILL: "), **{"left out " + k: v for k, v in left.items()}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--predecessor", type=Path)
    ap.add_argument("--first", action="store_true")
    ap.add_argument("--out", required=True, type=Path)
    for x in ("--state", "--ledger", "--session"):
        ap.add_argument(x, default="")
    a = ap.parse_args()
    if a.out.exists():
        print("ERROR", a.out, "exists; a draft never overwrites")
        return 2
    if bool(a.predecessor) == a.first or (a.predecessor and not a.predecessor.is_file()):
        print("ERROR name the predecessor with --predecessor, or say --first")
        return 2
    old = lint_handoff.fields(a.predecessor.read_text(encoding="utf-8-sig")) if a.predecessor else {}
    where = a.state or lint_handoff.place(old, "LINE_STATE")
    ledger = a.ledger or lint_handoff.ledger_of(old.get("LESSON_LEDGER", ""))[0]
    if not where or not ledger:
        print("ERROR the predecessor names no LINE_STATE or LESSON_LEDGER: give --state and --ledger (a new state file is created, one per line of work)")
        return 2
    record = a.session or records.find_record()
    if not record:
        print("NOTE no readable record of this session: what the user said and the files written are not filled in")
    try:
        text, n = build(a.out.resolve(), a.predecessor.resolve() if a.predecessor else None, os.path.abspath(where), os.path.abspath(ledger), record)
    except (OSError, ValueError) as exc:
        print("ERROR", exc)
        return 2
    a.out.write_text(text, encoding="utf-8")
    print("DRAFT", a.out, " · ".join(f"{k} {v}" for k, v in n.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
