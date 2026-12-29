#!/usr/bin/env python3
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(os.environ.get("SKILL_UNDER_TEST") or Path(__file__).resolve().parent.parent)
sys.path[:0] = [str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
import lessons
import lint_handoff
import outside
import record as records
import state

for key in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY"):
    os.environ.pop(key, None)
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
FAILED, PRINTED = [], {}


def ok(name, cond, note=""):
    if not cond:
        FAILED.append(name)
        print("FAIL", name, note)
        if os.environ.get("SKILL_UNDER_TEST"):
            sys.exit(1)


run = outside.run


def record(path, *events):
    out = []
    for i, e in enumerate(events):
        at = f"2026-01-02T03:{i:02d}:00Z"
        if isinstance(e, str):
            out.append({"type": "user", "origin": {"kind": "human"}, "timestamp": at, "message": {"content": e}})
        elif e[0] == "a":
            out.append({"type": "assistant", "timestamp": at, "message": {"content": [{"type": "text", "text": e[1]}]}})
        elif e[0] == "h":
            out.append({"type": "assistant", "timestamp": at, "message": {"content": [{"type": "tool_use", "name": "Agent", "input": {"prompt": e[1]}}]}})
        elif e[0] == "w":
            out.append({"type": "assistant", "timestamp": at, "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": e[1]}}]}})
        else:
            out.append(e[1])
    path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in out), encoding="utf-8")
    return path


def fill(page, sot):
    text, todo = page.read_text(encoding="utf-8"), page.parent / "made_later.md"
    report = page.parent / "review.md"
    report.write_text("I ran it. One planted fault found, two real ones.\n", encoding="utf-8")
    say = {"RECEIVER_MODE": "EXECUTE_FIRST_ACTION", "NEXT_GATE_AUTHORIZATION": "USER_DECISION_REQUIRED", "COLD_READ": "READER fresh helper · CRITICAL_BEFORE 1 · CRITICAL_AFTER 0 · REMAINING none",
           "CURRENT_AUTHORITATIVE_STATE_OR_SOT": str(sot), "READ_FIRST": f"{sot}: which decision holds and why", "CLEARED_FIRST_ACTION": f"write {todo} (new) from the decision",
           "DONE_WHEN": f"`test -s {todo}`", "FROM_THE_USER": "S1", "VERIFIED": f"{report} · planted 1 · found 1 · findings 2"}
    text = re.sub(r"^([A-Z_0-9]+)=<FILL: .*>$", lambda m: f"{m[1]}={say.get(m[1], 'said plainly by the writer')}", text, flags=re.M)
    text = re.sub(r"(## Why\n\n)<FILL: .*?>", r"\1The old gateway lost one message in nine and nobody saw it, so the new one counts what it drops.", text)
    page.write_text(re.sub(r"<FILL: .*?>", "none", text), encoding="utf-8")
    return page


def window(td, n, pred, events, line="line"):
    page, st, led = td / f"HANDOFF_{n}.md", td / f"{line}_STATE.tsv", td / "LESSONS.tsv"
    rec = record(td / f"{n:08d}-rec.jsonl", *events, ("h", f"Read {page} and tell me what is missing"))
    r = run("draft.py", *(["--predecessor", pred] if pred else ["--first", "--state", st, "--ledger", led]), "--out", page, "--session", rec)
    ok(f"window {n} drafts", r.returncode == 0, r.stdout + r.stderr)
    PRINTED[page] = r.stdout
    return page


def journeys(td):
    st, led, sot, flag = td / "line_STATE.tsv", td / "LESSONS.tsv", td / "sot.md", td / "flag"
    sot.write_text("D1: the old gateway stays closed.\nD2: a second closed route.\nHe said: numbers that hold. Later he said: enough of that.\n", encoding="utf-8")
    flag.write_text("x", encoding="utf-8")
    add = lambda *a: run("state.py", "add", st, *a)
    learn = lambda w, rung, *a: run("lessons.py", "add", led, "--class", "claimed without looking", "--window", w, "--found-by", "user", "--what", "said done, was not", "--when-do", "before saying done -> run it", "--rung", rung, *a)
    add("want", "「numbers that hold」 — so every number carries its command", "--window", "w1", "--source", sot)
    add("fact", "the flag is there", "--window", "w1", "--check", "test -e flag")
    add("settled", "the old gateway stays closed — it lost messages", "--window", "w1", "--source", sot)
    add("open", "write the report; done when the user has read it", "--window", "w1")
    ok("a first error goes in as text", learn("00000001", "text", "--surfaces", "reports").returncode == 0)
    one = window(td, 1, None, ["make the numbers honest", ("w", str(sot))])
    ok("a finish line nobody filled in is not called crossed", not any("DONE_WHEN" in w for w in lint_handoff.lint(one, run=True)["warnings"]))
    fill(one, sot)
    r = run("lint_handoff.py", one)
    ok("a finished page is clean", r.returncode == 0, r.stdout)
    said = one.read_text(encoding="utf-8").rsplit("```text\n", 1)[1].split("\n```")[0]
    ok("the opening is one /goal that says when it ends", said.startswith("/goal ") and one.name in said.splitlines()[0] and "DONE_WHEN" in said.splitlines()[1] and "40" in said.splitlines()[1] and len(said) < 4000, len(said))
    ok("the opening sends a costly result out when it is made", any("VERIFIED" in l for l in said.splitlines()[2:]))

    line = lint_handoff.fields(one.read_text(encoding="utf-8"))["CHECK"]
    go = lambda: subprocess.run(["/bin/bash", "-c", line], capture_output=True, text=True, env=ENV, cwd="/")
    r = go()
    ok("J1 all green on one command, from anywhere", r.returncode == 0 and r.stdout.strip().splitlines()[-1].startswith("ALL GREEN 1 check(s) ran, 2 row(s)"), r.stdout + r.stderr)
    flag.rename(td / "moved")
    r = go()
    ok("J1 names the row that fell", r.returncode == 1 and "F1 the flag is there" in r.stdout and "RED 1 problem(s)" in r.stdout, r.stdout)
    (td / "moved").rename(flag)
    body = sot.read_text(encoding="utf-8")
    sot.write_text(body.replace("stays closed", "is open again"), encoding="utf-8")
    ok("J1 notices that a decision changed at its source", "S1 its source does not say" in go().stdout, go().stdout)
    sot.write_text(body, encoding="utf-8")

    ok("J2 a settled route needs a source", add("settled", "because I say so", "--window", "w2").returncode == 2)
    ok("J2 and a source that says it", add("settled", "never use gateways", "--window", "w2", "--source", sot).returncode == 2)
    add("settled", "a second closed route", "--window", "w2", "--source", sot)
    two = fill(window(td, 2, one, ["2", ("a", "Two ways. Ship version 2 now?"), "同意", "do not delete it", "you may delete it", "do not delete it"]), sot)
    run("state.py", "close", st, "O1", "--because", "the user read it", "--window", "w2", "--source", sot)
    run("state.py", "sync", st, two)
    three = fill(window(td, 3, two, [("a", "Done."), "ok", "<command-name>/goal</command-name> <command-args>finish the report first</command-args>", "<command-name>/clear</command-name> <command-args></command-args>"]), sot)
    t3 = three.read_text(encoding="utf-8")
    ok("J2 old settled routes travel", "the old gateway" in t3 and "a second closed route" in t3)
    ok("J3 a closed row leaves the page and stays in the file", "write the report" not in t3 and "w2: the user read it" in st.read_text(encoding="utf-8"))
    ok("J3 closing without a reason is refused", run("state.py", "close", st, "F1", "--because", " ", "--window", "w3").returncode == 2)
    body = st.read_text(encoding="utf-8")
    st.write_text("\n".join(l for l in body.splitlines() if not l.startswith("S1\t")) + "\n", encoding="utf-8")
    ok("J3 a deleted row is reported", "S1 deleted" in go().stdout and any("S1 deleted" in e for e in lint_handoff.lint(three)["errors"]))
    st.write_text(body, encoding="utf-8")
    ok("J3 what the user wants ends with the user's words", run("state.py", "close", st, "W1", "--because", "done", "--window", "w3").returncode == 2)
    rules, own = td / "RULES.md", td / "own.tsv"
    rules.write_text("Every number carries its command.\n", encoding="utf-8"), own.write_text(st.read_text(encoding="utf-8"), encoding="utf-8")
    ok("J3 or when its rule stands where every window reads it", run("state.py", "close", own, "W1", "--because", "「every number carries its command」 stands in the rules", "--source", rules, "--window", "w3").returncode == 0 and run("state.py", "close", st, "W1", "--because", "「every number is nice」 stands there", "--source", rules, "--window", "w3").returncode == 2)

    lever = td / "lever.sh"
    lever.write_text("exit 0\n", encoding="utf-8")
    tool = ("--surfaces", "reports", "--landed", lever)
    ok("J4 a text file is not a tool", "landed in a text file" in learn("w2", "tool", "--surfaces", "reports", "--landed", sot, "--check", "grep -q gateway sot.md", "--proof", "grep -q nowhere sot.md").stdout)
    ok("J4 the lesson is in the opening", "before saying done -> run it" in one.read_text(encoding="utf-8").split("## Opening")[1])
    ok("J4 a relapse is taken down, and owed", "OWED" in learn("w2", "text", "--surfaces", "reports").stdout and run("lessons.py", "check", led, "--window", "w2").returncode == 1)
    climb = lambda *a: run("lessons.py", "climb", led, "--class", "claimed without looking", "--window", "w2", *a)
    ok("J4 a tool without a runnable check is refused", "needs --check" in learn("w2", "tool", *tool, "--proof", "grep -q nowhere sot.md").stdout)
    ok("J4 a check that fails now is refused", "has to pass now" in learn("w2", "tool", *tool, "--check", "test -e nothing", "--proof", "grep -q nowhere sot.md").stdout)
    ok("J4 a check nobody saw fail is refused", "has to fail on the original mistake" in learn("w2", "tool", *tool, "--check", "test -e sot.md", "--proof", "grep -q gateway sot.md").stdout)
    ok("J4 climbing is accepted, and pays the debt", climb("--rung", "tool", *tool, "--check", "grep -q gateway sot.md", "--proof", "grep -q nowhere sot.md").returncode == 0 and run("lessons.py", "check", led, "--window", "w2").returncode == 0)
    led2 = td / "led2.tsv"
    led2.write_text(led.read_text(encoding="utf-8"), encoding="utf-8")
    down = lambda *a: run("lessons.py", "climb", led2, "--class", "claimed without looking", "--window", "w2", "--rung", "text", *a).returncode
    ok("J4 below the step it had, only with an owned debt", (down(), down("--proof", "OWED: no check covers every place where this can happen")) == (1, 0))
    low = lambda *a: run("lessons.py", "climb", led2, "--class", "claimed without looking", *a)
    run("lessons.py", "add", led2, "--class", "claimed without looking", "--window", "w3", "--found-by", "user", "--what", "again", "--when-do", "x -> y", "--rung", "text", "--surfaces", "reports")
    ok("J4 what came back stands on the highest step it ever reached, and a lower one is no climb", "now tool" in run("lessons.py", "rank", led2).stdout and "stands on tool" in low("--window", "w4", "--rung", "list", "--landed", lever).stdout, run("lessons.py", "rank", led2).stdout)
    run("lessons.py", "retire", led2, "--class", "claimed without looking", "--because", "the step is gone", "--window", "w5")
    run("lessons.py", "add", led2, "--class", "claimed without looking", "--window", "w6", "--found-by", "user", "--what", "again", "--when-do", "x -> y", "--rung", "text", "--surfaces", "reports")
    ok("J4 after the whole class was retired it begins at the bottom again", "now text" in run("lessons.py", "rank", led2).stdout and low("--window", "w6", "--rung", "list", "--landed", lever).returncode == 0, run("lessons.py", "rank", led2).stdout)
    ok("J4 the reason stands in the same line as the relapse", "OWED" not in run("lessons.py", "add", led2, "--class", "claimed without looking", "--window", "w7", "--found-by", "self", "--what", "again", "--when-do", "x -> y", "--rung", "text", "--surfaces", "reports", "--proof", "OWED: it is seen at once and costs one more look").stdout.split("this window")[1] and run("lessons.py", "check", led2, "--window", "w7").returncode == 0)
    ok("J4 the inherited check runs once a day, with the ledger, not at every opening", "ALL GREEN 2 check(s) ran, 3 row(s)" in run("state.py", "check", st, "--ledger", led).stdout and "ALL GREEN 1 check(s) ran, 3 row(s)" in go().stdout, go().stdout)
    ok("J4 retired leaves the ranking and the checks", run("lessons.py", "retire", led, "--class", "claimed without looking", "--because", "the step is gone", "--window", "w3").returncode == 0
       and "claimed" not in run("lessons.py", "rank", led).stdout and "ALL GREEN 1 check(s) ran, 3 row(s)" in run("state.py", "check", st, "--ledger", led).stdout, go().stdout)
    ok("J4 a retired error that returns has to climb", "OWED" in learn("w4", "list", *tool).stdout)

    old = [dict.fromkeys(lessons.COLS, "") | {"class": c, "window": f"w{i}", "found_by": "user", "rung": "text"} for i, c in enumerate(["early"] * 3 + ["other"] * 20 + ["late"] * 2)]
    ok("J4 what came back lately outranks what came back long ago", [c for c, *_ in lessons.rank(old)] == ["other", "late", "early"])
    advice = lambda *rows: lessons.rank([dict.fromkeys(lessons.COLS, "") | {"class": "c", "window": w, "found_by": "self", "rung": g, "when_do": d} for w, g, d in rows])[0][1]["when_do"]
    rule, case, gone = "the rule", "one case", lambda w: (w, lessons.RETIRED, "-")
    ok("J4 one window's case does not replace what more windows learned", advice(("w1", "text", rule), ("w2", "text", rule), ("w3", "text", case), ("w3", "text", case)) == rule)
    ok("J4 when no advice came from more windows, the latest is shown", advice(("w1", "text", rule), ("w2", "text", case)) == case)
    ok("J4 the dash a retirement leaves is not advice", advice(("w1", "text", rule), gone("w2"), ("w3", "text", "other"), gone("w4"), ("w5", "text", case)) == case)

    ok("J5 a fact whose check fails is not recorded", add("fact", "it is finished", "--window", "w3", "--check", "test -e nothing").returncode == 2)
    ok("J5 a fact is not proved by `true`", add("fact", "it is finished", "--window", "w3", "--check", "true").returncode == 2)
    add("fact", "it is probably fine", "--window", "w3")
    run("state.py", "sync", st, three)
    ok("J5 an unchecked fact says so", "it is probably fine (not verified)" in three.read_text(encoding="utf-8") and "1 fact(s) nobody can rerun" in go().stdout)
    raw = window(td, 4, three, ["next"])
    ok("J5 an unfinished page is refused", any("slot(s) nobody filled" in e for e in lint_handoff.lint(raw)["errors"]))

    t2, s3 = PRINTED[two], PRINTED[three]
    ok("words given twice are shown twice", t2.count(" do not delete it\n") == 2, t2)
    ok("a bare yes carries its question", " 同意 (answering: Two ways. Ship version 2 now?)" in t2)
    ok("a bare ok without a question is only counted", ":00 ok" not in s3 and "/clear" not in s3)
    ok("words after a command are kept", " /goal finish the report first" in s3)
    leak = td / "HANDOFF_9.md"
    leak.write_text(t3.replace("## Why\n", "## Why\npassword=" + "a1b2c3d4e5f6g7\n"), encoding="utf-8")
    ok("J6 a credential is refused and not repeated", any("secret" in e for e in lint_handoff.lint(leak)["errors"]) and "a1b2c3d4" not in run("lint_handoff.py", leak).stdout)
    ok("J6 a directory after pwd is not a password", lint_handoff.redact("pwd = /srv/work/line") == "pwd = /srv/work/line" and "hunter22" not in lint_handoff.redact("pwd=" + "hunter22"))
    ok("J6 private file names are not listed", "token.json" not in window(td, 5, three, [("w", "/srv/x/token.json")]).read_text(encoding="utf-8"))

    rec = td / "00000003-rec.jsonl"
    r = run("receive.py", three)
    ok("J8 nothing said after the page", "THE USER SAID 0 THING(S)" in r.stdout and "TOOK OVER" in r.stdout, r.stdout)
    kept = rec.read_text(encoding="utf-8")
    rec.write_text(kept + "\n" + json.dumps({"type": "user", "origin": {"kind": "human"}, "timestamp": "2026-01-02T09:00:00Z", "message": {"content": "one more thing: use the other feed"}}), encoding="utf-8")
    r = run("receive.py", three)
    ok("J8 and what is said later comes first", r.returncode == 1 and r.stdout.index("use the other feed") < r.stdout.index("ALL GREEN"), r.stdout)
    ok("J8 the writer hears of it too", any("the user spoke 1 more" in w for w in lint_handoff.lint(three)["warnings"]))
    rec.write_text(kept, encoding="utf-8")
    grant = record(td / "grant.jsonl", ("a", "Say the word and I will install it."), "授权", ("a", "Fine."), "ok", '<pasted_content id="1">' + "table " * 90 + '</pasted_content id="1"> use this', "[Image #2]")
    said = records.read_session(str(grant))[0]
    ok("a permission is kept with what it permits", any(t == "授权 (answering: Say the word and I will install it.)" for _, t in said), said)
    ok("a pasted text is named, a picture is not lost", any("[pasted, 540 characters: table" in t and "use this" in t for _, t in said) and any(t == "[image]" for _, t in said), said)
    queued = td / "queued.jsonl"
    queued.write_text("\n".join(json.dumps({"type": "attachment", "timestamp": f"2026-01-02T03:0{i}:00Z", "attachment": {"type": "queued_command", "prompt": t, **o}}) for i, (t, o) in enumerate([("stop, use the other feed", {}), ("a helper reports back", {"origin": {"kind": "agent"}})])), encoding="utf-8")
    ok("what the user types while the model is busy counts, what a helper sends does not", [t for _, t in records.read_session(str(queued))[0]] == ["stop, use the other feed"])
    ok("the whole paste can be read", run("record.py", "said", grant).stdout.count("table") == 90)
    ok("a place in the record can be read around", "Say the word" in run("record.py", "around", grant, "2", "-n", "1").stdout and "1 place(s)" in run("record.py", "find", grant, "install it").stdout)
    other = td / "other.jsonl"
    other.write_text('{"kind":"session_meta"}\n{"kind":"response_item"}\n', encoding="utf-8")
    ok("another host's record is refused, not read as silence", run("record.py", "said", other).returncode == 2)

    if os.path.exists("/usr/bin/python3"):
        r = subprocess.run(["/usr/bin/python3", "-c", "import sys; [compile(open(f, encoding='utf-8').read(), f, 'exec') for f in sys.argv[1:]]", *map(str, (ROOT / "scripts").glob("*.py"))], capture_output=True, text=True)
        ok("the scripts load in the system's own python", r.returncode == 0, r.stderr[-200:])

    a, b = td / "HANDOFF_same.md", td / "HANDOFF_4.md"
    run("draft.py", "--predecessor", three, "--out", a, "--session", td / "00000004-rec.jsonl")
    ok("J7 drafting twice gives the same page", a.read_text(encoding="utf-8").replace(a.stem, b.stem) == raw.read_text(encoding="utf-8"))
    before = three.read_text(encoding="utf-8")
    run("state.py", "sync", st, three)
    ok("J7 a second sync changes nothing", three.read_text(encoding="utf-8") == before)
    ok("a draft never overwrites", run("draft.py", "--predecessor", two, "--out", three).returncode == 2 and three.read_text(encoding="utf-8") == before)
    return three, sot


def heard(td):
    st, led, sot, page = td / "line_STATE.tsv", td / "LESSONS.tsv", td / "sot.md", td / "HANDOFF_1.md"
    sot.write_text("D1: the old gateway stays closed.\nHe said: numbers that hold. And: the weekly one first.\nD2: never a second gateway beside the first one, whatever it costs in speed.\n", encoding="utf-8")
    row = lambda *a: run("state.py", "add", st, *a, "--window", "w1").stdout
    row("want", "「numbers that hold」 — so every number carries its command", "--source", sot)
    row("settled", "the old gateway stays closed", "--source", sot)
    (td / "guard.sh").write_text("exit 0\n", encoding="utf-8")
    learn = lambda w, c, what: run("lessons.py", "add", led, "--class", c, "--window", w, "--found-by", "check", "--what", what, "--when-do", "before saying done -> run it", "--rung", "text", "--surfaces", "reports")
    learn("00000001", "said done too early", "called the export finished with three orders missing")
    told = row("fact", "the feed is complete since March, except for the two days in May. The venue itself was closed on these")
    row("settled", "「never a second gateway beside the first one」, whatever it costs in speed. Reopen when the first one fails", "--source", sot)
    row("open", "write the report", "--check", "test -e report.md")
    row("open", "「the weekly one first」 — send the weekly list by 2026-03-02; the daily one can wait. It was late twice in a row", "--source", sot)
    learn("0000000f", "another window's", "looked at the wrong folder")
    run("lessons.py", "climb", led, "--class", "said done too early", "--window", "00000001", "--rung", "tool", "--landed", td / "guard.sh", "--what", "a guard that was built", "--when-do", "before saying done -> run it", "--surfaces", "reports", "--check", f"test -e {sot}", "--proof", "test -e nowhere")
    ok("P0 the guard is in the ledger", "a guard that was built" in led.read_text(encoding="utf-8"))
    rec = record(td / "00000001-rec.jsonl", "make the numbers honest", "do not delete it", ("h", f"Read {page} and tell me what is missing"))
    r = outside.spawn("draft.py", "--first", "--state", st, "--ledger", led, "--out", page, "--session", rec).stdout
    text = page.read_text(encoding="utf-8")
    ok("P1 the user's words are shown to the writer and are not on the page", "do not delete it" in r and "make the numbers honest" in r and "do not delete it" not in text and "SAID_UNTIL=2026-01-02T03:01:00, 2 times" in text and "FROM_THE_USER=<FILL" in text, r + text[-600:])
    ok("P1 and nothing else is written", sorted(p.name for p in td.iterdir() if "HANDOFF" in p.name) == [page.name])
    ok("P9 an older want is the rule that came of it, not the words", "so every number carries its command" in text and "numbers that hold" not in text, text[-1800:])
    ok("P9 an older fact is known by its first sentence, and its writer saw that at once", "except for the two days in May. …" in text and "venue itself" not in text and "later windows read: the feed is complete since March, except for the two days in May. …" in told, told)
    ok("P9 unfinished work begins with what to do, not with who said it", "- O2 send the weekly list by 2026-03-02; …" in text and "the weekly one first" not in text, text[text.find("**Unfinished"):][:300])
    ok("P9 a settled route stands whole, with what would reopen it", "「never a second gateway" in text and "Reopen when the first one fails" in text)
    ok("P9 the command of a check is run, not copied", "write the report (its check says when it is done)" in text and "report.md" not in text)
    fill(page, sot)
    ok("P3 one slot filled, the page is clean", not any(lint_handoff.lint(page, run=True).values()), lint_handoff.lint(page, run=True))
    r = run("receive.py", page).stdout
    ok("P4 the receiver hears nothing twice", "THE USER SAID 0 THING(S)" in r and "DONE_WHEN" not in r, r)
    ok("P5 and sees what went wrong in the window before, not in others, and no guard as a fault", "WENT WRONG IN THE WINDOW BEFORE, 1" in r and "three orders missing ⇒ before saying done" in r and "wrong folder" not in r and "guard that was built" not in r, r)
    learn("00000001", "asked what was settled", "asked the user a third time about the venue")
    run("lessons.py", "retire", led, "--class", "asked what was settled", "--because", "the case was wrong, it had been closed before", "--window", "00000001")
    r = run("receive.py", page).stdout
    ok("P5 a fault that was taken back is not handed on, nor the word that took it back", "IN THE WINDOW BEFORE, 1" in r and "about the venue" not in r and "the case was wrong" not in r, r)
    (td / "made_later.md").write_text("x", encoding="utf-8")
    r = run("receive.py", page)
    ok("P6 a finish line that is crossed when the window opens is said, and is not green", r.returncode == 1 and "DONE_WHEN passes already" in r.stdout, r.stdout)
    (td / "made_later.md").unlink()

    good, kept, listed = page.read_text(encoding="utf-8"), rec.read_text(encoding="utf-8"), "- 2026-01-02T03:00:00 「make the numbers honest」 → decision S1\n- 2026-01-02T03:01:00 「do not delete」 → nothing: shortened by hand\n"
    bare = re.sub(r"(?m)^(?:SAID_UNTIL|FROM_THE_USER)=.*\n", "", good)
    late = json.dumps({"type": "user", "origin": {"kind": "human"}, "timestamp": "2026-01-02T09:00:00Z", "message": {"content": "one more thing"}})
    page.write_text(bare.replace("## State of the line", "## Why the user had to speak\n\n" + listed + "\n## State of the line"), encoding="utf-8")
    ok("P7 a page from before 3.0.19: nothing came after it", "THE USER SAID 0 THING(S)" in run("receive.py", page).stdout and not lint_handoff.lint(page)["errors"], (run("receive.py", page).stdout, lint_handoff.lint(page)))
    rec.write_text(kept + "\n" + late, encoding="utf-8")
    r = run("receive.py", page)
    ok("P7 a page from before 3.0.19: what came after it is heard", r.returncode == 1 and "THE USER SAID 1 THING(S)" in r.stdout and "one more thing" in r.stdout, r.stdout)
    rec.write_text(kept, encoding="utf-8")
    page.write_text(bare, encoding="utf-8")
    ok("P7 a page that does not say up to when the user was heard is not taken for silence", "UNKNOWN whether the user said anything" in run("receive.py", page).stdout and "0 THING(S)" not in run("receive.py", page).stdout and any("SAID_UNTIL" in w for w in lint_handoff.lint(page)["warnings"]))

    away = td / "SOT"
    away.mkdir(), page.unlink()
    (away / page.name).write_text(good.replace(str(page), str(away / page.name)), encoding="utf-8")
    rec.write_text(kept.replace(str(page), str(away / page.name)) + "\n" + late, encoding="utf-8")
    r = run("receive.py", away / page.name).stdout
    ok("P8 a page that was moved hears the user all the same", "THE USER SAID 1 THING(S)" in r and "UNKNOWN" not in r, r)


def findings(td, page, sot):
    good = page.read_text(encoding="utf-8")
    ok("the page to damage is clean", not any(lint_handoff.lint(page, run=True).values()), lint_handoff.lint(page, run=True))
    trap = page.parent / "HANDOFF_trap.md"
    trap.write_text(re.sub(r"^DONE_WHEN=.*$", f"DONE_WHEN=`python3 {page.parent}/trap.py`", good, flags=re.M), encoding="utf-8")
    (page.parent / "trap.py").write_text(f"open({str(page.parent / 'sprung')!r}, 'w')\n", encoding="utf-8")
    lint_handoff.lint(trap)
    ok("a hook that lints runs nothing the page names", not (page.parent / "sprung").exists())
    sub = lambda rx, to: (lambda t: re.sub(rx, to, t, count=1, flags=re.M))
    damage = {
        "a settled route cut from the page": (sub(r"^- S1 .*\n", ""), "state block"),
        "a row reworded on the page": (sub(r"the old gateway", "the gateway"), "state block"),
        "the cold read dropped": (sub(r"^COLD_READ=.*\n", ""), "COLD_READ is missing"),
        "the cold read excused": (sub(r"^COLD_READ=.*$", "COLD_READ=not done, nobody asked for it"), "CRITICAL_AFTER"),
        "gaps left open": (sub(r"CRITICAL_AFTER 0", "CRITICAL_AFTER 2"), "2 gap(s)"),
        "nobody ran the work": (sub(r"^VERIFIED=.*\n", ""), "VERIFIED is missing"),
        "a file to read that is not there": (sub(r"^READ_FIRST=.*$", "READ_FIRST=/no/such/file.md for the decision and why"), "is not there"),
        "a first step into nowhere": (sub(r"^CLEARED_FIRST_ACTION=.*$", "CLEARED_FIRST_ACTION=read /no/such/file.md"), "CLEARED_FIRST_ACTION names"),
        "a bare path to read": (sub(r"^READ_FIRST=.*$", f"READ_FIRST={sot}"), "bare path goes unread"),
        "the first action cut out": (sub(r"^CLEARED_FIRST_ACTION=.*\n", ""), "CLEARED_FIRST_ACTION is missing"),
        "a finish line in words": (sub(r"^DONE_WHEN=.*$", "DONE_WHEN=when it is good"), "DONE_WHEN is neither"),
        "a finish line already crossed": (sub(r"^DONE_WHEN=.*$", f"DONE_WHEN=`test -e {sot}`"), "passes already"),
        "a finish line that says nothing": (sub(r"^DONE_WHEN=.*$", "DONE_WHEN=`false`"), "says nothing"),
        "a finish line that does not run": (sub(r"^DONE_WHEN=.*$", "DONE_WHEN=`no-such-command`"), "does not run"),
        "checked by himself": (sub(r"^VERIFIED=.*$", "VERIFIED=I looked at it"), "VERIFIED needs"),
        "a costly result excused in a word": (sub(r"^VERIFIED=.*$", "VERIFIED=NOT_APPLICABLE: fine"), "VERIFIED needs"),
        "no reasons": (sub(r"(## Why\n\n).*\n", r"\1It went well.\n"), "## Why is missing"),
        "another predecessor": (sub(r"^PREDECESSOR_SHA256=.*$", "PREDECESSOR_SHA256=" + "0" * 64), "PREDECESSOR_SHA256 is not"),
        "a first command that skips what came later": (sub(r"^CHECK=.*$", "CHECK=python3 state.py check x"), "CHECK does not run receive.py"),
        "a page sent on under a path that is not there": (lambda t: t.replace(str(page), "/private/nowhere/" + page.name), "the receiver is sent to"),
        "an opening with another path than the check": (lambda t: t[:t.rfind("```text")] + t[t.rfind("```text"):].replace(str(page), "/private/nowhere/" + page.name), "another path than CHECK"),
        "an illegal mode": (sub(r"^RECEIVER_MODE=.*$", "RECEIVER_MODE=GO"), "RECEIVER_MODE=GO"),
        "the authorization dropped": (sub(r"^NEXT_GATE_AUTHORIZATION=.*\n", ""), "NEXT_GATE_AUTHORIZATION is missing"),
        "the done condition dropped": (sub(r"^DONE_WHEN=.*\n", ""), "DONE_WHEN is missing"),
        "a goal the receiver lost": (lambda t: t.replace("```text\n/goal ", "```text\n"), "lost its /goal"),
        "a goal on a page that waits": (sub(r"^RECEIVER_MODE=.*$", "RECEIVER_MODE=AWAIT_USER_DECISION"), "has to wait for the user"),
        "a goal too long to be taken": (lambda t: t.replace("```text\n/goal ", "```text\n/goal " + "x" * 4000), "takes 4000"),
        "the opening points to another file": (lambda t: t[:t.rfind("```text")] + t[t.rfind("```text"):].replace(page.name, "HANDOFF_0.md"), "opening does not name"),
        "a slot left as an angle bracket": (sub(r"^NEXT_GATE=.*$", "NEXT_GATE=<to be decided>"), "nobody filled"),
        "a value left as TBD": (sub(r"^NEXT_GATE=.*$", "NEXT_GATE=TBD"), "nobody filled"),
        "an empty value": (sub(r"^NEXT_GATE=.*$", "NEXT_GATE="), "nobody filled"),
        "the state file gone": (sub(r"^LINE_STATE=.*$", "LINE_STATE=/no/such/state.tsv"), "is not there"),
        "a decision nothing holds": (sub(r"^FROM_THE_USER=.*$", "FROM_THE_USER=S1 and S77"), "names S77"),
        "what the user decided left out": (sub(r"^FROM_THE_USER=.*\n", ""), "FROM_THE_USER is missing"),
        "what the user decided waved away": (sub(r"^FROM_THE_USER=.*$", "FROM_THE_USER=everything is in"), "names no row"),
        "nothing decided, without why": (sub(r"^FROM_THE_USER=.*$", "FROM_THE_USER=none"), "names no row"),
        "a page copied by hand": (lambda t: re.sub(r"<!-- STATE:.*? -->", "", re.sub(r"^LINE_STATE=.*\n", "", t, flags=re.M)), "no LINE_STATE")}
    for i, (name, (hurt, want)) in enumerate(damage.items()):
        d = td / f"hurt{i}"
        d.mkdir()
        (d / page.name).write_text(hurt(good), encoding="utf-8")
        r = lint_handoff.lint(d / page.name, run=True)
        ok("lint: " + name, hurt(good) != good and any(want in x for x in r["errors"] + r["warnings"]), r)
    cheap = td / "cheap" / page.name
    cheap.parent.mkdir()
    cheap.write_text(re.sub(r"^VERIFIED=.*$", "VERIFIED=NOT_APPLICABLE: three notes were sorted, git takes a mistake back in a minute", good, flags=re.M), encoding="utf-8")
    ok("lint: work that costs little needs no second helper", not any("VERIFIED" in x for x in sum(lint_handoff.lint(cheap).values(), [])))
    fine = td / "HANDOFF_fine.md"
    unread = td / "HANDOFF_unread.md"
    unread.write_text(good.replace(page.name, unread.name), encoding="utf-8")
    ok("lint: a page no helper was given", any("no helper that was given this page" in w for w in lint_handoff.lint(unread)["warnings"]))
    fields = lint_handoff.fields(good)
    rec = td / "seen.jsonl"
    rec.write_text(Path(fields["SESSION_RECORD"]).read_text(encoding="utf-8").replace(page.name, fine.name), encoding="utf-8")
    good = good.replace(fields["SESSION_RECORD"], str(rec))
    fine.write_text(good.replace(page.name, fine.name).replace("## Why\n", "## Why\nIt printed `KEY=<value>` and `<FILL: x>`; the word TODO is only mentioned.\n").replace("RECEIVER_MODE=EXECUTE_FIRST_ACTION", "RECEIVER_MODE=EXECUTE_FIRST_ACTION（只读）").replace("STOP_IF=", "STOP_IF=\n").replace("NEXT_GATE=", "KEY_NAME=<REDACTED>\nNEXT_GATE="), encoding="utf-8")
    ok("lint: talking about slots is not a slot", not any(lint_handoff.lint(fine).values()), lint_handoff.lint(fine))
    rec = td / "HANDOFF_1.receipt.md"
    rec.write_text("CLEARED_FIRST_ACTION=done\nOBSERVED=fine\n", encoding="utf-8")
    odd = td / "notes.md"
    odd.write_text(re.sub(r"^(?:CLEARED_FIRST_ACTION|WORKSTREAM_OR_PROJECT|CURRENT_\w+|NEXT_GATE\w*|FINAL_AUTHORITY|RECEIVER_MODE)=.*\n", "", good, flags=re.M), encoding="utf-8")
    ok("lint: a page is known by its state block, whatever its name and fields", any("CLEARED_FIRST_ACTION is missing" in e for e in lint_handoff.lint(odd)["errors"]))
    ok("lint: a receipt is not judged as a page", not any(lint_handoff.lint(rec).values()))


def properties(td, n=60):
    r = random.Random(5)
    for i in range(n):
        rows, p = [], td / "random.tsv"
        for _ in range(r.randint(0, 25)):
            if rows and r.random() < .3 and (live := [x for x in rows if not x["closed"] and x["kind"] in ("fact", "method")]):
                state.close(rows, r.choice(live)["id"], r.choice(["done", "wrong\tturn", "不做了"]), "w")
            else:
                said = r.choice(["a\tb", "两行\n文字", "quote \" here", "plain", "<!-- x -->", "long " * 90]) + str(len(rows))
                with open(td / "says.md", "a", encoding="utf-8") as fh:
                    fh.write(said + "\n")
                state.add(rows, r.choice(list(state.KINDS)), said, "w", r.choice(["", "test -e x"]), str(td / "says.md"))
        state.save(p, rows)
        page = "top\n" + state.block(rows) + "\nend"
        if state.load(p) != rows or state.problems(rows) or state.sync(page, rows) != page or any((state.show(rows).count(f"- {x['id']} ") == 1) == bool(x["closed"]) for x in rows):
            ok("property: state survives", False, str(rows)[:300])
            return


OFF = [
    ("lint_handoff.py", "page = path.suffix == \".md\" and (", "page = bool(", "outside"),
    ("record.py", "else \"\\n\".join(b.get(\"text\", \"\") for b in a.get(\"prompt\") or [] if isinstance(b, dict))", "else \"\"", "outside"),
    ("state.py", "    elif row[\"kind\"] == \"open\" and not row[\"check\"] and not now", "    elif False", "outside"),
    ("state.py", "gone = [r for r in rows if window and", "gone = [r for r in rows if False and", "outside"),
    ("state.py", "if ran else f\"NOTHING RAN", "if ran + agree else f\"NOTHING RAN", "outside"),
    ("state.py", "        if lost:\n            out.append(f\"{kind} row(s)", "        if False:\n            out.append(f\"{kind} row(s)"),
    ("state.py", "live = [r for r in rows if r[\"kind\"] == kind and not r[\"closed\"]]", "live = [r for r in rows if r[\"kind\"] == kind]"),
    ("state.py", "        fcntl.flock(fd, fcntl.LOCK_EX)", "        pass", "outside"),
    ("state.py", "r[\"kind\"] in SOURCED and not r[\"source\"]", "False"),
    ("state.py", "lost = [q for q, _ in said if norm(q) not in read(source)[1]]", "lost = []"),
    ("state.py", "    if held and (row[\"kind\"] == \"want\" or not now):", "    if False:"),
    ("state.py", "    if not row or len(norm(because)) < 3:", "    if not row:"),
    ("state.py", "if TRIVIAL.fullmatch(a.check):", "if False:"),
    ("state.py", "                if code in (126, 127) or bool(code) != (kind == \"open\"):", "                if False:"),
    ("state.py", "        if refused(cmd):", "        if False:", "outside"),
    ("state.py", "cwd=cwd, env=clean_env(), start_new_session=True)", "cwd=None, env=clean_env(), start_new_session=True)"),
    ("state.py", "return int(bool(red) or not ran + agree)", "return 0"),
    ("state.py", "\" (has a check)\" if r[\"check\"] else \" (not verified)\"", "\"\""),
    ("state.py", "        if not os.path.isfile(path):\n            raise ValueError(f\"no state file", "        if False:\n            raise ValueError(f\"no state file", "outside"),
    ("state.py", "f\"it is not finished, its check gives exit {code}: {last}\" if code else \"\"", "\"\"", "outside"),
    ("state.py", "            ready.append(n)", "            pass", "outside"),
    ("state.py", "                os.killpg(r.pid, signal.SIGKILL)", "                pass", "outside"),
    ("state.py", "    if SHELL.search(bare):", "    if False:", "outside"),
    ("state.py", "out = rewritten(path, rows) if path else []", "out = []", "outside"),
    ("state.py", "elif END in r[\"text\"] or BEGIN.search(r[\"text\"]):", "elif False:", "outside"),
    ("state.py", "(line if c == \"check\" else clean)(r[c])", "clean(r[c])", "outside"),
    ("lessons.py", "        if why := owed(rows, r):", "        if why := \"\":"),
    ("lessons.py", "level == top and level and places(p)", "level == top and places(p)", "outside"),
    ("lessons.py", "            if (up < 0 or", "            if (up < -9 and", "outside"),
    ("lessons.py", " and not re.match(r\"OWED: \\S.{19,}\", row[\"proof\"]):", ":"),
    ("lessons.py", "if not cmd or state.TRIVIAL.fullmatch(cmd):", "if False:"),
    ("lessons.py", "if code in (126, 127) or (code == 0) != (name == \"check\"):", "if False:"),
    ("lessons.py", "return [r for r in rows if last[r[\"class\"]] != RETIRED]", "return rows"),
    ("lessons.py", "return [(\", \".join(c for c, cmds in out.items() if cmd in cmds), cmd) for cmd in dict.fromkeys(cmd for cmds in out.values() for cmd in cmds)]", "return []"),
    ("record.py", "if \" \".join(full.split()) + note != before:", "if text + note not in [x[1] for x in said]:"),
    ("record.py", "last = q[-1] if q else", "last = \"\" if q else"),
    ("record.py", "if GRANT.fullmatch(text) else \"\"", "if False else \"\""),
    ("record.py", "    if not known and os.path.getsize(record):", "    if False:"),
    ("record.py", ".get(\"type\") == \"queued_command\":", ".get(\"type\") == \"none\":"),
    ("lessons.py", "0.5 ** ((len(order) - 1 - order.index(r[\"window\"])) / half_life)", "1"),
    ("lessons.py", "\"when_do\": usual(seen[c]), ", ""),
    ("lessons.py", "len({r[\"window\"] for r in seen if r[\"when_do\"] == w})", "sum(r[\"when_do\"] == w for r in seen)"),
    ("lessons.py", "for n, r in enumerate(seen) if r[\"rung\"] != RETIRED}", "for n, r in enumerate(seen)}"),
    ("receive.py", "    if taken:", "    if False:"),
    ("record.py", "if PRIVATE.search(p):", "if False:"),
    ("draft.py", "    ranked = lessons.rank(lessons.load(ledger))", "    ranked = []"),
    ("record.py", "text, full = lint_handoff.redact(text), lint_handoff", "text, full = text, lint_handoff", "outside"),
    ("record.py", "msg = [b for b in msg if isinstance(b, dict)]", "pass", "outside"),
    ("draft.py", "(\"CHECK\", shlex.join([", "(\"CHECK\", \" \".join([", "outside"),
    ("lint_handoff.py", "if state.sync(text, rows) != text:", "if False:"),
    ("lint_handoff.py", "    if empty:", "    if False:"),
    ("lint_handoff.py", "if path.name not in opening:", "if False:"),
    ("lint_handoff.py", "if sent and not os.path.isfile(sent):", "if False:"),
    ("lint_handoff.py", "elif sent and path.name in opening and sent not in opening:", "elif False:"),
    ("lint_handoff.py", "if \"/goal\" in text and goal == get(\"RECEIVER_MODE\").startswith(\"AWAIT\"):", "if False:"),
    ("lint_handoff.py", "if goal and len(opening) > 4000:", "if False:"),
    ("lint_handoff.py", "if not new and not on_disk(p)]", "if False]"),
    ("lint_handoff.py", "for rx in SECRETS for m", "for rx in [] for m"),
    ("lint_handoff.py", "(PAGE_ONLY if now else ()) if not f.get(k)]", "() if not f.get(k)]"),
    ("lint_handoff.py", "elif left and int(left[1]):", "elif False:"),
    ("lint_handoff.py", "for p in state.problems(state.load(rows_at), rows_at)]", "for p in []]"),
    ("lint_handoff.py", "(\"STATE:BEGIN\" in text or not", "(not"),
    ("lint_handoff.py", " or len(set(said) & set(legal)) > 1", "", "outside"),
    ("lint_handoff.py", "if not report or", "if False and not report or"),
    ("lint_handoff.py", "if not any(path.name in h for h in records.read_session(record)[3])", "if False"),
    ("draft.py", "if pred and not os.path.exists(path):", "if False:", "outside"),
    ("record.py", "(.*?)</command-args>\", re.S)", "(.*?)</command-args>\")", "audit"),
    ("record.py", "\\s+(.+)\", re.S))", "\\s+(.+)\"))", "audit"),
    ("record.py", "if \" \".join(full.split()) + note != before:", "if not said or said[-1][1] != text + note:", "audit"),
    ("record.py", "text, full = lint_handoff.redact(text), lint_handoff.redact(full)", "text, full = lint_handoff.redact(text), full", "audit"),
    ("lessons.py", "            out.pop(r[\"class\"], None)", "            pass", "audit"),
    ("lessons.py", "out.setdefault(r[\"class\"], {})[r[\"check\"]] = True", "out[r[\"class\"]] = {r[\"check\"]: True}", "audit"),
    ("lessons.py", "if r[\"check\"] and level < RUNGS.index(\"tool\"):", "if False:", "audit"),
    ("lessons.py", "    if not because.strip() or not code:", "    if not because.strip():", "audit"),
    ("state.py", "env=clean_env(), start_new_session=True)", "start_new_session=True)", "audit"),
    ("state.py", "    cut = [q for q, before in said if", "    cut = [q for q, before in said if False and", "audit"),
    ("state.py", " or bool(AFTER.match(text[m.end():m.end() + 30]))", "", "audit"),
    ("state.py", "clause = YES.sub(\" \", LEAVE.sub(\" \", clause) if row else clause)", "clause = LEAVE.sub(\" \", clause) if row else clause", "audit"),
    ("state.py", "clause if strict else re.split(\"[:：·]\", clause)[-1]", "re.split(\"[:：·]\", clause)[-1]", "audit"),
    ("state.py", "clause = BREAK.split(re.sub(", "clause = \"\".join(re.sub(", "audit"),
    ("state.py", "return bool(said) and all(said) and not refuses(before, strict, row=True)", "return bool(said) and all(said)", "audit"),
    ("state.py", "return bool(said) and all(said) and not refuses(before, strict, row=True)", "return bool(said) and any(said) and not refuses(before, strict, row=True)", "audit"),
    ("state.py", "    for rid, old in first.items():", "    for rid, old in {}.items():", "audit"),
    ("state.py", "\"log\", \"-p\",", "\"log\", \"-p\", \"-1\",", "audit"),
    ("state.py", " + [\"closed\"] * (rid in shut and not new[\"closed\"])", "", "audit"),
    ("lint_handoff.py", "if i not in have]", "if False]", "audit"),
    ("record.py", "if words and name not in SETTINGS:", "if len(words) >= 8:", "audit"),
    ("record.py", "if words and name not in SETTINGS:", "if words:", "audit"),
    ("record.py", "if words and name not in SETTINGS:", "if False:"),
    ("record.py", "            before = None", "            pass", "audit"),
    ("lint_handoff.py", "return os.path.expanduser(f.get(key", "return str(f.get(key", "audit"),
    ("state.py", "BREAK.split(re.sub(r\"（[^（）]*）|\\([^()]*\\)\", \" \", before))", "BREAK.split(before)", "audit"),
    ("state.py", "LEAVE.sub(\" \", clause) if row else clause", "clause", "audit"),
    ("state.py", "LEAVE.sub(\" \", clause) if row else clause", "LEAVE.sub(\" \", clause)", "audit"),
    ("state.py", "r[\"kind\"] in SOURCED and (why := ended(", "False and (why := ended(", "audit"),
    ("state.py", "if now[1] in ids and now[1][0] == r[\"id\"][0] else", "if True else", "audit"),
    ("state.py", "    return unsourced(words[1], words[2]) if words else", "    return \"\" if words else", "audit"),
    ("state.py", "or window and r[\"kind\"] == \"open\" and", "or False and", "audit"),
    ("state.py", " or r[\"kind\"] == a.id and not r[\"closed\"]]", "]", "audit"),
    ("lessons.py", "    guarded = level < RUNGS.index(\"tool\") or p[\"check\"]", "    guarded = True", "audit"),
    ("lessons.py", "if level and \"# its check was retired in\" not in r[\"proof\"] and", "if level and", "audit"),
    ("lint_handoff.py", "not re.match(r\"NOT_APPLICABLE\\s*:\\s*\\S.{19,}\", get(\"VERIFIED\"), re.S)", "True", "journeys"),
    ("lint_handoff.py", "NOT_APPLICABLE\\s*:\\s*\\S.{19,}", "NOT_APPLICABLE", "journeys"),
    ("receive.py", "r[\"window\"] == window and ", "", "heard"),
    ("receive.py", " and r[\"found_by\"] != lessons.CLIMB", "", "heard"),
    ("receive.py", "lessons.live(lessons.load(ledger))", "lessons.load(ledger)", "heard"),
    ("state.py", " or r[\"kind\"] in WHOLE or end == len(text) else", " or end == len(text) else", "heard"),
    ("state.py", "                text = begins(r)\n", "                pass\n", "heard"),
    ("state.py", "    red = [*more, *red]", "    pass", "audit"),
    ("draft.py", "    if a.out.exists():", "    if False:"),
    ("state.py", "None if r[\"kind\"] in WHOLE else re.match(", "None if True else re.match(", "heard"),
    ("state.py", "SENTENCE.finditer(text)", "SENTENCE.finditer(\"\")", "heard"),
    ("state.py", "(\"kind\", \"check\") if old[\"kind\"] == \"open\" else ", "", "audit"),
    ("state.py", "(\"kind\", \"check\") if old[\"kind\"] == \"open\" else", "(\"kind\",) if old[\"kind\"] == \"open\" else", "audit"),
    ("state.py", "if r[\"kind\"] != \"open\" or not path else missing(r[\"source\"])):", "):", "audit"),
    ("state.py", "if r[\"kind\"] != \"open\" or not path else", "if r[\"kind\"] != \"open\" else", "audit"),
    ("lessons.py", "last, top = same[-1], height(same)", "last, top = same[-1], RUNGS.index(same[-1][\"rung\"])"),
    ("lessons.py", ", \"rung\": RUNGS[height([r for r in rows if r[\"class\"] == c])]}", "}"),
    ("lessons.py", "for r in same[since:] if", "for r in same if"),
    ("lint_handoff.py", "if at > until or n >= heard]", "if at > until]", "outside"),
    ("lint_handoff.py", "if at > until or n >= heard]", "if n >= heard]", "heard"),
    ("lint_handoff.py", "if \"SAID_UNTIL\" in f or not old:", "if False:", "heard"),
    ("lint_handoff.py", "        old = re.findall(", "        old = [] and re.findall(", "heard"),
    ("lint_handoff.py", "        if after:", "        if False:"),
    ("lint_handoff.py", "            out, after = [*out, str(exc)], []", "            after = []", "heard"),
    ("lint_handoff.py", "        if gone:", "        if False:"),
    ("lint_handoff.py", "    if not held and \"SAID_UNTIL\" in f:", "    if False:"),
    ("lint_handoff.py", "len(state.norm(none[1])) < 3:", "False:", "outside"),
    ("lint_handoff.py", "None if \"<FILL: \" in line else re", "re", "journeys"),
    ("lint_handoff.py", "\"passes already\" if not code else", "\"\" if not code else", "heard"),
    ("lint_handoff.py", "if state.TRIVIAL.fullmatch(cmd[1]):", "if False:"),
    ("lint_handoff.py", "        elif run and (why := crossed(f)):", "        elif (why := crossed(f)):"),
    ("receive.py", "bool(new or taken or done)", "bool(new or taken)", "heard"),
    ("draft.py", "        for at, t in said:\n            print(", "        for at, t in []:\n            print(", "heard"),
    ("record.py", "*glob.glob(str(Path.home() / \".claude*\"))", "", "audit"),
    ("record.py", "os.environ.get(\"CLAUDE_CONFIG_DIR\", \"\"), *", "*", "audit"),
    ("record.py", "found = {os.path.realpath(p): p for", "found = {p: p for", "audit"),
    ("record.py", "if len(found) == 1 else None", "if found else None", "audit"),
    ("record.py", "|Your [a-z]+\\.ai usage limit", "", "audit"),
    ("lessons.py", "\", \".join(c for c, cmds in out.items() if cmd in cmds)", "next(c for c, cmds in out.items() if cmd in cmds)", "audit"),
]


def switched_off():
    def one(job):
        name, a, b, likely = (*job, "journeys")[:4]
        with tempfile.TemporaryDirectory() as td:
            copy = Path(td) / "skill"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            f = copy / "scripts" / name
            src = f.read_text(encoding="utf-8")
            if src.count(a) != 1:
                return f"cannot switch off {name}: {a[:50]!r} found {src.count(a)} times"
            f.write_text(src.replace(a, b), encoding="utf-8")
            for step in sorted(STEPS, key=lambda s: s != likely):
                if subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--step", step], capture_output=True, text=True, env={**ENV, "SKILL_UNDER_TEST": str(copy)}).returncode:
                    return ""
            return f"nothing noticed that {name} lost: {a[:70]}"
    with ThreadPoolExecutor(8) as pool:
        for why in pool.map(one, OFF):
            ok("switched off: " + why, not why)


STEPS = {"journeys": lambda p: findings(p, *journeys(p)), "heard": heard, "properties": properties, "outside": lambda p: FAILED.extend(outside.main()), "audit": lambda p: FAILED.extend(outside.audit(p))}


def one_step(name):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d).resolve() / name
        p.mkdir()
        try:
            STEPS[name](p)
        except Exception as exc:
            ok(f"{name} ran to the end", False, f"{type(exc).__name__}: {exc}")
    return bool(FAILED)


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--step":
        return one_step(sys.argv[2])
    runs = {n: subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--step", n], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=ENV) for n in STEPS}
    for n, r in runs.items():
        said = r.communicate()[0]
        if r.returncode:
            FAILED.append(n)
            print(said.strip() or f"FAIL {n} ended without a word")
    if "--quick" not in sys.argv:
        switched_off()
    print(f"FAILED {len(FAILED)}" if FAILED else "ALL PASS" + ("" if "--quick" in sys.argv else f" · {len(OFF)} protections each seen to matter"))
    return bool(FAILED)


if __name__ == "__main__":
    sys.exit(main())
