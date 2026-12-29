#!/usr/bin/env python3
"""Draft a handoff page. A machine fills in what a machine can know; what needs judgement is left as <FILL: ...>, which lint refuses.

  draft.py --predecessor OLD.md --out NEW.md [--state LINE_STATE.tsv] [--ledger LESSONS.tsv] [--session RECORD.jsonl]
  draft.py --first --out NEW.md --state LINE_STATE.tsv --ledger LESSONS.tsv        a line's first handoff

Filled in: where this window's full record is, and up to when the user had been heard · the open rows of the line's state file · the error classes most likely to return · the files this window wrote and
whether they are committed. Printed, not written down: what the user said in this window, so that whatever of it still counts gets its row before anyone reads the page.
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
The last reply has to pass too: the result first and the proof of it, then what was not reached, what was not checked, what you decided yourself; what the user must decide comes with a recommendation, the gain and the cost; every "none", "all" or "done" says where you looked.
Read it whole, then run its CHECK line before anything else. It shows what the user said after the page was written, which counts more than the page, what went wrong in the window before and what to do instead, and calls RED what is no longer true.
Everything else that was said is in SESSION_RECORD: python3 {here}/record.py find SESSION_RECORD "words" (or said, around); never open it whole.
Then, before the first edit, say in three lines of your own: what it looks like when it is done, and which counts where the page and later words disagree · what will prove it, what you do first, what that leaves out · which error below could happen here and what you do instead.
Then do CLEARED_FIRST_ACTION. When you are corrected, proved wrong, or a check fails, record it at once with python3 {here}/lessons.py add {ledger} and use the replacement the next time it comes up.
A result whose mistake is costly (money, something that runs with nobody watching, what cannot be undone, a number the user decides from) is run by a helper who did not make it as soon as you claim it, not at the handoff; its report goes into VERIFIED.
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


def rows_for(pred, path):
    if pred and not os.path.exists(path):
        raise ValueError(f"{path} is not there. Name the state file of this line with --state. A line from before version 3 is imported once with 3.0.15, see the README")
    return state.load(path)


def slot(s):
    return f"<FILL: {s}>"


def build(page, pred, state_path, ledger, record):
    said, wrote, left, _ = records.read_session(record) if record else ([], [], {}, [])
    window = Path(record).stem[:8] if record else "unknown"
    rows = rows_for(pred, state_path)
    if not os.path.exists(ledger):
        state.put(ledger, "\t".join(lessons.COLS) + "\n")
    ranked = lessons.rank(lessons.load(ledger))
    here = Path(__file__).resolve().parent
    kernel = [
        ("WORKSTREAM_OR_PROJECT", slot("the goal, concrete enough to verify, and why it matters; a target you chose yourself is marked as yours")),
        ("CURRENT_POSITION", slot("one line each: where the work stands · how far the best this route can give is from the number that was asked for: measured, or NOT MEASURED · what has run on the real thing, what only on an imitation. A figure that a row holds stays there")),
        ("CURRENT_AUTHORITATIVE_STATE_OR_SOT", slot("path of the source that decides")),
        ("CHECK", shlex.join(["python3", "-B", str(here / "receive.py"), str(page)])),
        ("CLEARED_FIRST_ACTION", slot("one action that can visibly fail, and why this one serves the goal; for an action on every instance, the search for the whole set. What to do when it fails is a row of the state, not a branch here")),
        ("READ_FIRST", slot("each file, and what to take from it")),
        ("DONE_WHEN", slot("one `command` that fails now, passes by this work and not by an older result, and waits for nobody else; or USER: what the user will see")),
        ("LOOKS_RIGHT_BUT_WRONG_IF", slot("the two or three likeliest ways in which this passes while the result is wrong")),
        ("STOP_IF", slot("what ends it early")),
        ("RECEIVER_MODE", slot("EXECUTE_FIRST_ACTION or AWAIT_USER_DECISION")),
        ("NEXT_GATE", slot("the next decision that is not yours")),
        ("NEXT_GATE_AUTHORIZATION", slot("AUTHORIZED, NOT_AUTHORIZED or USER_DECISION_REQUIRED")),
        ("FINAL_AUTHORITY", slot("who decides")),
        ("FROM_THE_USER", slot("read what the user said in this window (printed with this draft; again: record.py said SESSION_RECORD). What was decided, corrected or forbidden there, or pointed the way the work should go, as the rows and ledger classes that hold it; write the missing ones first. Or none: and why")),
        ("SESSION_RECORD", record or slot("where this window's full record is")), ("SAID_UNTIL", (f"{max(at for at, _ in said)}, {len(said)} times" if said else "NONE") if record else "UNKNOWN: no readable record"),
        ("LINE_STATE", state_path), ("LESSON_LEDGER", f"{ledger} window={window}"),
        ("PREDECESSOR_HANDOFF_ID", str(pred) if pred else "NONE"),
        ("PREDECESSOR_SHA256", hashlib.sha256(pred.read_bytes()).hexdigest() if pred else "NONE"),
        ("VERIFIED", slot("who ran the work without having made it: path of the report · planted n · found n · findings n, or NOT_APPLICABLE: why a mistake in it costs little and can be undone")),
        ("COLD_READ", slot("READER who · CRITICAL_BEFORE n · CRITICAL_AFTER n · REMAINING none or what"))]
    text = "\n".join([
        f"# {slot('line, date, what this window changed')}", "", "```text", *(f"{k}={v}" for k, v in kernel), "```", "",
        "## Why", "", slot("only what no file or record says in a minute: why the route changed · what was tried and dropped, and the reason · what the next window would wrongly believe · what this may have cost or broken"), "",
        "## State of the line", "", "A shortened row whole: `" + shlex.join(["python3", str(here / "state.py"), "show", state_path]) + " ID`", "", state.block(rows, window), "",
        "## Files this window wrote", "", *(file_state(wrote) or ["none recorded"]), slot("files written by commands or by helpers: the record does not list them"), "",
        "## Opening for the receiver", "", "The user pastes the block as it is. `/goal` keeps the window going until a second model sees one of the three endings; take that word off the page when RECEIVER_MODE is AWAIT_USER_DECISION.", "", "```text", OPENING.format(page=page, here=here, ledger=ledger),
        *([""] + [f"{n}. {c} · {len(v)}x · {now['when_do']}" for n, (c, now, v) in enumerate(ranked, 1)] if ranked else []), "```", ""])
    return text, said, {"times the user spoke": len(said), "files": len(wrote), "rows shown": sum(not r["closed"] for r in rows), "bytes of state": len(state.block(rows, window).encode()), "open slots": text.count("<FILL: "), **{"left out " + k: v for k, v in left.items()}}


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
        print("ERROR the predecessor names no LINE_STATE or LESSON_LEDGER: give --state and --ledger, the files of this line")
        return 2
    record = a.session or records.find_record()
    if not record:
        print("NOTE no readable record of this session: what the user said and the files written are not filled in")
    try:
        text, said, n = build(a.out.resolve(), a.predecessor.resolve() if a.predecessor else None, os.path.abspath(where), os.path.abspath(ledger), record)
    except (OSError, ValueError) as exc:
        print("ERROR", exc)
        return 2
    a.out.write_text(text, encoding="utf-8")
    print("DRAFT", a.out, " · ".join(f"{k} {v}" for k, v in n.items()))
    if said:
        print("WHAT THE USER SAID IN THIS WINDOW. What decides, corrects or forbids something, or points the way the work should go, needs its row, as a rule; then FROM_THE_USER names the rows:")
        for at, t in said:
            print(f"── {at} {records.quote(t)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
