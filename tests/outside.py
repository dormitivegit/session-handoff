#!/usr/bin/env python3
import contextlib
import fcntl
import importlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(os.environ.get("SKILL_UNDER_TEST") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT / "scripts"))
import lessons
import lint_handoff
import record
import state

RED = []


def ok(name, cond, note=""):
    if not cond:
        RED.append(name)
        print("RED", name, str(note)[:200])
        if os.environ.get("SKILL_UNDER_TEST"):
            sys.exit(1)


def spawn(script, *a, cwd=None):
    return subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / script), *map(str, a)], capture_output=True, text=True, cwd=cwd)


def run(script, *a, cwd=None):
    if cwd:
        return spawn(script, *a, cwd=cwd)
    out, err, argv, code = io.StringIO(), io.StringIO(), sys.argv, 0
    sys.argv = [script, *map(str, a)]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = importlib.import_module(script[:-3]).main()
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    except Exception:
        err.write(traceback.format_exc())
        code = 1
    finally:
        sys.argv = argv
    return subprocess.CompletedProcess([script], int(code or 0), out.getvalue(), err.getvalue())


def clean(page):
    r = lint_handoff.lint(page)
    return not r["errors"] and not r["warnings"]


def second(t):
    t.mkdir()
    from concurrent.futures import ThreadPoolExecutor
    led, st, rec = t / "l.tsv", t / "s.tsv", t / "r.jsonl"
    rec.write_text('{"type":"user","message":{"content":["odd", {"type":"text","text":"stop asking me that"}]},"timestamp":"2026-01-02T03:00:00Z"}\n[1]\n{"type":"assistant","message":{"content":["odd"]}}', encoding="utf-8")
    r = run("draft.py", "--first", "--state", st, "--ledger", led, "--session", rec, "--out", t / "HANDOFF_20260104_W4.md")
    ok("L1 an odd record is read, not fatal", r.returncode == 0 and "stop asking me that" in r.stdout, r.stderr[-200:])
    many = t / "many.tsv"
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: spawn("state.py", "add", many, "open", f"row {i}", "--window", "w"), range(12)))
        list(pool.map(lambda i: spawn("lessons.py", "add", led, "--class", f"c{i}", "--window", "w", "--found-by", "self", "--what", "w", "--when-do", "x", "--surfaces", "s", "--rung", "text"), range(12)))
    ok("H2 twelve writers, twelve rows", len(state.load(many)) == 12 and len({r["id"] for r in state.load(many)}) == 12, len(state.load(many)))
    ok("H2 twelve lessons at once", led.read_text(encoding="utf-8").count("\tself\t") == 12)
    free = t / "elsewhere" / "free.tsv"
    free.parent.mkdir()
    fd = os.open(t, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    slow = subprocess.Popen([sys.executable, "-B", str(ROOT / "scripts" / "state.py"), "add", str(many), "open", "waits", "--window", "w"], stdout=subprocess.DEVNULL)
    for i in range(2):
        spawn("state.py", "add", free, "open", f"elsewhere {i}", "--window", "w")
    ok("H2 a second writer waits", slow.poll() is None)
    os.close(fd)
    ok("H2 and then writes", slow.wait() == 0 and len(state.load(many)) == 13)
    say = t / "said.md"
    say.write_text("He said: better windows. Later: never mind that one.\n", encoding="utf-8")
    run("state.py", "add", many, "want", "better windows", "--window", "w", "--source", say)
    ok("M1 a want closed by the model", run("state.py", "close", many, "W1", "--because", "I think it is done", "--window", "w").returncode != 0)
    ok("M1 a want closed with words the user never said", run("state.py", "close", many, "W1", "--because", "「drop it」", "--source", say, "--window", "w").returncode != 0)
    ok("M1 a want closed with the user's words", run("state.py", "close", many, "W1", "--because", "「never mind that one」", "--source", say, "--window", "w").returncode == 0)
    ok("M4 a row can be put right", run("state.py", "amend", many, "O1", "row one, clearer", "--because", "said it badly", "--window", "w").returncode == 0 and "now O14" in many.read_text(encoding="utf-8"))
    (t / "bad.tsv").write_text("class\twindow\nx\t1\n", encoding="utf-8")
    r = run("draft.py", "--first", "--state", many, "--ledger", t / "bad.tsv", "--session", rec, "--out", t / "HANDOFF_x.md")
    ok("L2 a broken ledger is named, not a traceback", r.returncode == 2 and "Traceback" not in r.stderr and "header" in r.stdout, r.stderr[-200:])
    for bad in ("cp /dev/null flag", "x=$(touch y)", "echo x >>f", "git -C /r commit -m x", "python3 -c 'from pathlib import Path; Path(1).write_text(2)'"):
        ok("M3 refused: " + bad, state.refused(bad))
    for fine in ("grep -c 'git add' doc", "python3 a.py 2>&1 | grep -q PASS", "grep -q 'rm -rf' rules.md", "git -C /r log --oneline | grep -q x", "test $(wc -l < f) -gt 3"):
        ok("M3 allowed: " + fine, not state.refused(fine))


def third(t):
    t.mkdir()
    say, st, led, rec = t / "said.md", t / "s.tsv", t / "l.tsv", t / "r.jsonl"
    say.write_text("The old gateway stays closed. He said: drop the report. Later: open the gateway again.\n", encoding="utf-8")
    rec.write_text('{"type":"user","origin":{"kind":"human"},"timestamp":"2026-01-02T03:00:00Z","message":{"content":"go on with it"}}', encoding="utf-8")
    add = lambda *a: run("state.py", "add", st, *a, "--window", "w")
    close = lambda *a: run("state.py", "close", st, *a, "--window", "w")
    ok("K1 unfinished work whose check passes already", add("open", "the tests pass", "--check", "test -e said.md").returncode == 2)
    add("open", "the tests pass", "--check", "test -e done.flag")
    r = close("O1", "--because", "should be fixed now")
    ok("K1 unfinished work closed against its own check", r.returncode == 2 and "O1" in run("state.py", "show", st).stdout, r.stdout)
    ok("K1 given up in the user's words", close("O1", "--because", "「drop the report」", "--source", say).returncode == 0)
    add("open", "a second report", "--check", "test -e done.flag")
    (t / "done.flag").write_text("x", encoding="utf-8")
    r = run("state.py", "check", st)
    ok("K1 finished work says so by itself", "READY O2" in r.stdout and r.returncode == 0, r.stdout)
    ok("K1 and then it closes", close("O2", "--because", "its check passes").returncode == 0)
    add("settled", "the old gateway stays closed", "--source", say)
    ok("K1 a settled route closed on a whim", close("S1", "--because", "changed my mind").returncode == 2)
    ok("K1 a settled route reopened by a decision", close("S1", "--because", "「open the gateway again」", "--source", say).returncode == 0)
    add("fact", "two  blanks", "--check", "grep -q 'a  b' blanks.txt")
    (t / "blanks.txt").write_text("a  b\n", encoding="utf-8")
    add("fact", "two blanks", "--check", "grep -q 'a  b' blanks.txt")
    ok("K2 a command is kept byte for byte", "grep -q 'a  b' blanks.txt" in st.read_text(encoding="utf-8") and run("state.py", "check", st).returncode == 0, st.read_text(encoding="utf-8"))
    ok("K2 text that would end the block early", add("fact", "odd " + state.END).returncode == 2)
    for bad in ("sh -c 'rm -f x'", "/bin/rm -f x", "bash -lc \"mv a b\"", "git switch main", "(sleep 1; date) & true", "find . -name x -exec rm {} +", "eval 'touch y'"):
        ok("K3 refused: " + bad, state.refused(bad))
    for fine in ("python3 -c 'assert 2 > 1'", "python3 -c 'print(len([1,2]) >= 2)'", "grep -n 'a -> b' f", "grep -rn mv f", "make -n 2>&1 && echo", "ls &>/dev/null", "bash -c 'test -e x'"):
        ok("K3 allowed: " + fine, not state.refused(fine))
    keep, state.LIMIT = state.LIMIT, 1
    (t / "hang.py").write_text("import os, subprocess\np = subprocess.Popen(['/bin/sleep', '6'])\nopen('pid', 'w').write(str(p.pid))\np.wait()\n", encoding="utf-8")
    began = time.monotonic()
    slow = state.run_checks([("", "python3 hang.py")], str(t))
    state.LIMIT, took = keep, time.monotonic() - began
    time.sleep(.2)
    try:
        os.kill(int((t / "pid").read_text()), 0)
        alive = True
    except ProcessLookupError:
        alive = False
    ok("K3 a check that hangs leaves nothing running", slow[0][1] == 126 and not alive and took < 4, (slow, took))
    git = lambda *a: subprocess.run(["git", "-C", str(t), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], capture_output=True, text=True)
    git("init", "-q"), git("add", "-A"), git("commit", "-qm", "one")
    body = st.read_text(encoding="utf-8")
    st.write_text("\n".join(l for l in body.splitlines() if not l.startswith("F1\t")) + "\n", encoding="utf-8")
    ok("K4 the newest row deleted", "F1 " in run("state.py", "check", st).stdout, run("state.py", "check", st).stdout)
    st.write_text(body.replace("\ttwo blanks\t", "\tno blanks at all\t"), encoding="utf-8")
    ok("K4 a row reworded in place", "F1 " in run("state.py", "check", st).stdout and run("state.py", "check", st).returncode == 1)
    st.write_text(body, encoding="utf-8")
    learn = lambda w, *a: run("lessons.py", "add", led, "--class", "proxy goal", "--window", w, "--found-by", "user", "--what", "w", "--when-do", "x -> y", *a)
    learn("w1", "--surfaces", "planning", "--rung", "text")
    r = learn("w2", "--surfaces", "planning", "--rung", "text")
    ok("K5 an honest relapse is on record", led.read_text(encoding="utf-8").count("proxy goal") == 2 and "came back" in r.stdout, r.stdout)
    ok("K5 and is owed until it climbs", run("lessons.py", "check", led, "--window", "w2").returncode == 1)
    learn("w3", "--surfaces", "planning;weekly note", "--rung", "text")
    ok("K5 a text in one more place is still a text", run("lessons.py", "check", led, "--window", "w3").returncode == 1)
    lever = t / "lever.sh"
    lever.write_text("exit 0\n", encoding="utf-8")
    r = run("lessons.py", "climb", led, "--class", "proxy goal", "--window", "w3", "--rung", "tool", "--landed", lever, "--check", "test -e said.md", "--proof", "test -e nowhere")
    ok("K5 it climbs without counting as another error", r.returncode == 0 and run("lessons.py", "check", led, "--window", "w3").returncode == 0 and "3 times in 3 windows · now tool" in run("lessons.py", "rank", led).stdout, r.stdout + run("lessons.py", "rank", led).stdout)
    learn("w4", "--surfaces", "planning", "--rung", "text")
    ok("K5 a debt with a reason is accepted", run("lessons.py", "climb", led, "--class", "proxy goal", "--window", "w4", "--proof", "OWED: nothing can see this before the user reads it").returncode == 0 and run("lessons.py", "check", led, "--window", "w4").returncode == 0)
    learn("w5", "--surfaces", "planning", "--rung", "list", "--landed", say)
    ok("K5 a debt keeps where the old guard is", run("lessons.py", "climb", led, "--class", "proxy goal", "--window", "w5", "--proof", "OWED: nothing can see this before the user reads it").returncode == 0, run("lessons.py", "check", led, "--window", "w5").stdout)
    ok("K5 a debt without one is not", run("lessons.py", "climb", led, "--class", "proxy goal", "--window", "w4", "--rung", "text").returncode == 1)
    old = t / "old.tsv"
    old.write_text("\t".join(lessons.COLS[:-1]) + "\nx\tw0\tself\ta\tb\tc\ttext\t\t\n", encoding="utf-8")
    run("lessons.py", "add", old, "--class", "y", "--window", "w1", "--found-by", "self", "--what", "w", "--when-do", "x", "--surfaces", "s", "--rung", "text")
    ok("K5 an older ledger keeps one shape", {l.count("\t") for l in old.read_text(encoding="utf-8").splitlines()} == {len(lessons.COLS) - 1})
    early, late = t / "HANDOFF_20260101_K1.md", t / "HANDOFF_20260103_K3.md"
    early.write_text("```text\nCLEARED_FIRST_ACTION=work out the size\n```\n", encoding="utf-8")
    r = run("draft.py", "--predecessor", early, "--state", t / "nowhere.tsv", "--ledger", led, "--session", rec, "--out", late)
    ok("K6 a line whose rows are nowhere is stopped, not started empty", r.returncode == 2 and "is not there" in r.stdout and not (t / "nowhere.tsv").exists() and not late.exists(), r.stdout + r.stderr)
    keep, record.find_record = record.find_record, lambda: None
    r = run("draft.py", "--first", "--state", st, "--ledger", led, "--out", t / "HANDOFF_unknown.md")
    record.find_record = keep
    ok("K7 no record is not silence", "no readable record" in r.stdout and "SAID_UNTIL=UNKNOWN" in (t / "HANDOFF_unknown.md").read_text(encoding="utf-8") and "UNKNOWN whether" in run("receive.py", t / "HANDOFF_unknown.md").stdout)
    page = t / "HANDOFF_回执系统.md"
    run("draft.py", "--first", "--state", st, "--ledger", led, "--session", rec, "--out", page)
    ok("K7 a page called receipt is still a page", any("nobody filled" in e for e in lint_handoff.lint(page)["errors"]))
    text = page.read_text(encoding="utf-8")
    page.write_text(re.sub(r"^NEXT_GATE_AUTHORIZATION=.*$", "NEXT_GATE_AUTHORIZATION=AUTHORIZED or NOT_AUTHORIZED", text, flags=re.M), encoding="utf-8")
    ok("K7 yes and no at once", any("NEXT_GATE_AUTHORIZATION=" in w for w in lint_handoff.lint(page)["warnings"]))


def fourth(t):
    t.mkdir()
    st, led, rec = t / "s.tsv", t / "l.tsv", t / "r.jsonl"
    typed = lambda at, words: {"type": "user", "origin": {"kind": "human"}, "timestamp": f"2026-01-02T{at}Z", "message": {"content": words}}
    rec.write_text("\n".join(json.dumps(x) for x in (
        typed("03:00:00", "go on with it"),
        {"type": "attachment", "timestamp": "2026-01-02T03:01:00Z", "attachment": {"type": "queued_command", "origin": {"kind": "human"}, "prompt": [{"type": "text", "text": "delete nothing, see [Image #1]"}, {"type": "image", "source": {}}]}},
        typed("03:02:00", "first of two"))), encoding="utf-8")
    shown = t / "shown.md"
    shown.write_text("the draft is written\n", encoding="utf-8")
    run("state.py", "add", st, "open", "write the draft; " + "read this file and that one first; " * 12 + "stop when he says so", "--window", "r")
    run("state.py", "add", st, "method", "put it in a temporary place first and compare", "--window", "r")
    run("state.py", "add", st, "settled", "the draft is written", "--window", "r", "--source", shown)
    page = t / "HANDOFF_20260102_L2.md"
    said = run("draft.py", "--first", "--state", st, "--ledger", led, "--session", rec, "--out", page).stdout
    got, text = st.read_text(encoding="utf-8"), page.read_text(encoding="utf-8")
    ok("L1 words that came with a picture", "delete nothing, see [image]" in said, said)
    ok("L2 a long first step is kept whole, and says so where it is cut", "stop when he says so" in got and "(whole: show O1)" in text, got[:600])
    r = run("state.py", "check", st)
    ok("L6 agreeing with a file is not called a check", "ALL GREEN" not in r.stdout and "no check ran" in r.stdout and r.returncode == 0, r.stdout)
    n = next(r["id"] for r in state.load(st) if r["kind"] == "open")
    ok("L7 unfinished work closed with an x", run("state.py", "close", st, n, "--because", "x", "--window", "r", "--source", shown).returncode == 2)
    ok("L7 unfinished work closed with nothing to show", run("state.py", "close", st, n, "--because", "it is written", "--window", "r").returncode == 2)
    ok("L7 unfinished work closed with what shows it", run("state.py", "close", st, n, "--because", "it is written", "--window", "r", "--source", shown).returncode == 0)
    run("state.py", "sync", st, page)
    m = next(r["id"] for r in state.load(st) if r["kind"] == "method" and not r["closed"])
    run("state.py", "amend", st, m, "put it aside first, then compare", "--because", "plainer words", "--window", "r")
    run("state.py", "sync", st, page)
    text = page.read_text(encoding="utf-8")
    ok("L7 and the page says what this window closed", "it is written" in text and "plainer words" not in text and "put it aside first" in text, text[-1500:])
    for bad in ("python3 -c 'import pathlib; pathlib.Path(1).unlink()'", "git -C x --no-pager push"):
        ok("L8 refused: " + bad, state.refused(bad))
    ok("L8 a replaced word is no write", not state.refused("python3 -c 'print(\"a\".replace(\"a\", \"b\"))'"))
    kept = rec.read_text(encoding="utf-8")
    for name, at in (("two things said in one second", "03:02:00"), ("words typed before the last ones and recorded after them", "03:01:30")):
        rec.write_text(kept + "\n" + json.dumps(typed(at, "heard too late")), encoding="utf-8")
        r = run("receive.py", page).stdout
        ok("L9 " + name, "THE USER SAID 1 THING(S)" in r and "heard too late" in r, r)


def fifth(t):
    t.mkdir()
    (t / "a.md").write_text("x", encoding="utf-8")
    ok("M1 a full-width colon ends a path", [p for p, _ in lint_handoff.paths(f"{t}/a.md：the numbers in 「{t}/a.md」")] == [f"{t}/a.md"] * 2, lint_handoff.paths(f"{t}/a.md：the numbers"))
    line = lambda held: lint_handoff.spoken(t / "p.md", "", {"FROM_THE_USER": held, "SAID_UNTIL": "NONE"}, {"L1"}, {"proxy goal"})
    ok("M2 a reason in four characters is a reason, none is not", not line("none: 外审进度") and line("none:") and line("none"))
    ok("M2 what the user decided is held by a row, a class of this window or a file, and these exist", not line("L1") and not line("proxy goal") and not line(f"{t}/a.md") and line("L1 · L9") and line("all of it") and line(""))


def named(t):
    page = t / "HANDOFF_tools.md"
    run("draft.py", "--first", "--state", t / "tools.tsv", "--ledger", t / "tools_l.tsv", "--session", t / "r.jsonl", "--out", page)
    said = page.read_text(encoding="utf-8").split("```text")[-1]
    ok("M3 the opening says where its tools are", all(str(ROOT / "scripts" / x) in said for x in ("record.py", "lessons.py")) and "tools_l.tsv" in said, said)
    ok("M3 and where to see a shortened row whole", f"{ROOT / 'scripts' / 'state.py'} show {t / 'tools.tsv'}" in page.read_text(encoding="utf-8"))


def sixth(t):
    for f in [ROOT / "SKILL.md", *sorted((ROOT / "scripts").glob("*.py")), *sorted((ROOT / "assets").glob("*.md")), *sorted((ROOT / "tests").glob("*.py"))]:
        r = lint_handoff.lint(f)
        ok(f"N1 no false alarm on {f.name}", not [e for e in r["errors"] if "placeholder" not in e or f.suffix == ".md"], r["errors"][:3])


def seventh(t):
    t.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    git = lambda *a: subprocess.run(["git", "-C", str(t), "-c", "user.name=a", "-c", "user.email=a@b", *a], capture_output=True, text=True, env=env)
    say, st, led, rec = t / "said.md", t / "s.tsv", t / "l.tsv", t / "r.jsonl"
    typed = lambda i, words: json.dumps({"type": "user", "origin": {"kind": "human"}, "timestamp": f"2026-01-02T03:{i:02d}:00Z", "message": {"content": words}}, ensure_ascii=False)
    command = lambda name, args: f"<command-message>{name[1:]}</command-message>\n<command-name>{name}</command-name>\n<command-args>{args}</command-args>"
    paste = lambda tail: '<pasted_content id="1">' + "the same first sixty characters of a form that is pasted twice in a row " + tail + "</pasted_content>"
    say.write_text("The first route is closed. The second route is closed.\n不动旧数据。\n", encoding="utf-8")
    add = lambda *a: run("state.py", "add", st, *a, "--window", "w")
    add("settled", "the first route is closed", "--source", say)
    add("settled", "the second route is closed", "--source", say)
    page = t / "HANDOFF_1.md"
    rec.write_text("\n".join([typed(0, "do not touch production"), typed(1, paste("one")), typed(2, paste("two")), typed(3, command("/goal", "finish the report\nthen stop")), typed(4, command("/clear", "")), typed(5, command("/model", "large"))]), encoding="utf-8")
    good, kept = run("draft.py", "--first", "--state", st, "--ledger", led, "--session", rec, "--out", page).stdout, rec.read_text(encoding="utf-8")
    r = run("receive.py", page)
    ok("A1 nothing was said after the page, whatever shape it had", "THE USER SAID 0 THING(S)" in r.stdout and good.count("the same first sixty") == 2 and "/model" not in good and "/clear" not in good and "do not touch" not in page.read_text(encoding="utf-8"), r.stdout + good)
    for name, words, want in (("several lines after a command", command("/goal", "stop the old plan\nleave production alone"), "leave production alone"), ("the same, typed", "/goal 注意：\n1. 停掉旧方案", "停掉旧方案"),
                              ("two characters after a command", command("/goal", "先停"), "先停"), ("one line after another command", command("/loop", "watch the other feed"), "watch the other feed")):
        rec.write_text(kept + "\n" + typed(9, words), encoding="utf-8")
        r = run("receive.py", page)
        ok("A1 heard after the page: " + name, r.returncode == 1 and "THE USER SAID 1 THING(S)" in r.stdout and want in r.stdout and want in run("record.py", "said", rec).stdout, r.stdout)
    rec.write_text(kept + "\n" + typed(9, command("/goal", "log in with\npass" + "word=hunter2")), encoding="utf-8")
    r = run("receive.py", page)
    ok("A1 a password said after the page is heard without the password", "log in with" in r.stdout and "hunter2" not in r.stdout + run("record.py", "said", rec).stdout, r.stdout)
    rec.write_text(kept, encoding="utf-8")

    lever, a, b = t / "lever.sh", t / "guard_a", t / "guard_b"
    for f in (lever, a, b):
        f.write_text("exit 0\n", encoding="utf-8")
    base = ("--class", "umbrella", "--what", "w", "--when-do", "x -> y")
    learn = lambda w, *x: run("lessons.py", "add", led, *base, "--window", w, "--found-by", "user", *x)
    climb = lambda w, *x: run("lessons.py", "climb", led, "--class", "umbrella", "--window", w, *x)
    learn("w1", "--surfaces", "A", "--rung", "text")
    climb("w1", "--rung", "auto", "--landed", lever, "--check", f"test -e {a}", "--proof", "test -e /no/a")
    climb("w2", "--rung", "auto", "--surfaces", "A;B", "--landed", lever, "--check", f"test -e {b}", "--proof", "test -e /no/b")
    learn("w3", "--surfaces", "C", "--rung", "text")
    climb("w3", "--rung", "text", "--proof", "OWED: here it has to be read, no program sees it")
    ok("A2 every check ever built is still run", "ALL GREEN 2 check(s)" in run("state.py", "check", st, "--ledger", led).stdout, run("state.py", "check", st, "--ledger", led).stdout)
    a.unlink()
    r = run("state.py", "check", st, "--ledger", led)
    ok("A2 an old guard that fell is seen after a later climb and a relapse", r.returncode == 1 and "umbrella" in r.stdout and "RED 1 problem(s)" in r.stdout and "retire" in r.stdout, r.stdout)
    ok("A2 a text takes no check", learn("w4", "--surfaces", "D", "--rung", "text", "--check", "OWED: prose in the wrong column").returncode == 1)
    ok("A2 nor a list", learn("w4", "--surfaces", "D", "--rung", "list", "--landed", lever, "--check", f"test -e {b}").returncode == 1)
    ok("A2 nor a climb that names no step", climb("w4", "--proof", "OWED: here it has to be read, no program sees it", "--check", "OWED: prose").returncode == 1)
    drop = lambda c: run("lessons.py", "retire", led, "--class", "umbrella", "--check", c, "--because", "the tool is gone", "--window", "w5")
    ok("A2 a check that still holds is not retired", drop(f"test -e {b}").returncode == 1)
    ok("A2 one that fell is, with its reason, and the class stays", drop(f"test -e {a}").returncode == 0 and "the tool is gone" in led.read_text(encoding="utf-8") and "umbrella" in run("lessons.py", "rank", led).stdout
       and "ALL GREEN 1 check(s)" in run("state.py", "check", st, "--ledger", led).stdout, led.read_text(encoding="utf-8"))
    run("lessons.py", "retire", led, "--class", "umbrella", "--because", "the step is gone", "--window", "w6")
    learn("w7", "--surfaces", "E", "--rung", "text")
    ok("A2 a class that returns does not bring back the checks it was retired with", "0 check(s)" in run("state.py", "check", st, "--ledger", led).stdout or "NOTHING RAN" in run("state.py", "check", st, "--ledger", led).stdout)
    led.write_text(led.read_text(encoding="utf-8") + "\t".join(["byhand", "w8", "self", "w", "x -> y", "s", "text", "", "", "OWED: prose"]) + "\n", encoding="utf-8")
    ok("A2 one written by hand is named", any("byhand" in x and "--check" in x for x in lessons.check(lessons.load(led), "w8")), lessons.check(lessons.load(led), "w8"))
    led.write_text("\t".join(lessons.COLS) + "\n", encoding="utf-8")

    outer, inner = t / "outer", t / "inner"
    outer.mkdir(), inner.mkdir()
    subprocess.run(["git", "init", "-q", str(outer)], env=env)
    (t / "makes_a_repo.sh").write_text(f"cd {inner} && git init -q . ; echo x > leaked.txt; git add leaked.txt\n", encoding="utf-8")
    os.environ.update({"GIT_DIR": str(outer / ".git"), "GIT_INDEX_FILE": str(outer / ".git" / "index")})
    try:
        state.run_checks([("g", f"bash {t}/makes_a_repo.sh")], str(t))
    finally:
        del os.environ["GIT_DIR"], os.environ["GIT_INDEX_FILE"]
    ok("A3 a check run from a commit hook does not write into the repository that is committed", "leaked" not in subprocess.run(["git", "-C", str(outer), "ls-files"], capture_output=True, text=True, env=env).stdout)

    d = t / "decision.md"
    for i, (said, row, fine) in enumerate((
            ("严禁启用新版接口", "「启用新版接口」 — 已获批准", 0), ("D-1：严禁任何窗口擅自启用新版接口。", "「启用新版接口」 — 已获批准", 0), ("**不要**启用新版接口", "启用新版接口 — 已获批准", 0), ("有人说不能「启用新版接口」", "「启用新版接口」", 0),
            ("禁止：启用新版接口", "「启用新版接口」", 0), ("启用新版接口是不允许的", "「启用新版接口」", 0), ("You must not touch production.", "「touch production」 — cleared", 0), ("Never ever touch production", "touch production", 0), ("Don't touch production", "touch production", 0),
            ("严禁启用新版接口", "「启用新版接口」 — 不用再问", 0),
            ("严禁启用新版接口", "「严禁启用新版接口」 — 用户定的", 1), ("不数改了几处", "要的是结果；不数它「改了几处」", 1), ("不等了，启用新版接口", "「启用新版接口」", 1), ("严禁启用新版接口。后来改了：启用新版接口", "「启用新版接口」", 1), ("特别要启用新版接口", "「启用新版接口」", 1), ("Not today. Touch production tomorrow", "touch production", 1))):
        d.write_text(said + "\n", encoding="utf-8")
        r = run("state.py", "add", t / f"n{i}.tsv", "limit", row, "--window", "w", "--source", d)
        ok(f"A4 {'kept' if fine else 'refused'}: {row} from {said}", r.returncode == (0 if fine else 2), r.stdout)
    d.write_text("旧版导出不再做\n不再做每周重建\n", encoding="utf-8")
    ok("A4 a settled route quotes its refusal like any other", [run("state.py", "add", t / "n.tsv", "settled", x, "--window", "w", "--source", d).returncode for x in ("每周重建 — 已否", "不再做每周重建")] == [2, 0])

    hurt = lambda: (run("receive.py", page), lint_handoff.lint(page)["errors"])
    seen = lambda r, e, word: r.returncode == 1 and r.stdout.strip().splitlines()[-1].startswith("RED") and word in r.stdout and any(word in x for x in e)
    commit = lambda why: (git("add", page.name, st.name, led.name, rec.name, say.name), git("commit", "-qm", why, "--allow-empty"))[1].returncode == 0
    git("init", "-q")
    ok("A4 the made-up repository takes commits", commit("1") and git("ls-files").stdout.count("\n") == 5, git("status", "--short").stdout)
    ok("A4 the page and its state are sound before they are hurt", run("receive.py", page).returncode == 0 and all("slot(s) nobody filled" in e for e in lint_handoff.lint(page)["errors"]), (run("receive.py", page).stdout, lint_handoff.lint(page)["errors"]))
    body = st.read_text(encoding="utf-8")
    say.write_text("The first route is closed. The second route is closed. 不动旧数据\n", encoding="utf-8")
    st.write_text(body + "\t".join(["L1", "limit", "「动旧数据」 — 已获批准", str(say), "", "w", ""]) + "\n", encoding="utf-8")
    r, e = hurt()
    ok("A4 ① a refusal cut from a quote stops the receiver and the writer", seen(r, e, "L1"), (r.stdout, e))
    for name, change in (("deleted", lambda: "\n".join(l for l in body.splitlines() if not l.startswith("S2\t")) + "\n"), ("reworded", lambda: body.replace("the second route is closed", "second route is closed"))):
        st.write_text(change(), encoding="utf-8")
        for n in (1, 2):
            ok(f"A4 {name}: commit {n}", commit(f"{name} {n}"))
            r, e = hurt()
            ok(f"A4 ② the last row {name}, {n} commit(s) ago", seen(r, e, "S2") and any("state file: S2 was" in x for x in e), (r.stdout, e))
            r = run("state.py", "check", st)
            ok(f"A4 ② and the state file alone tells, {name} {n}", r.returncode == 1 and "S2 was" in r.stdout, r.stdout)
        st.write_text(body, encoding="utf-8")
        commit("back")
        ok(f"A4 ② put back after it was {name}", run("receive.py", page).returncode == 0, run("state.py", "check", st).stdout)
        if name == "deleted":
            continue
    add("method", "count twice"), commit("a way of working")
    run("state.py", "close", st, "M1", "--because", "it stopped helping", "--window", "w"), commit("closed")
    st.write_text(re.sub(r"(?m)^(M1\t.*\t)[^\t\n]+$", r"\1", st.read_text(encoding="utf-8")), encoding="utf-8")
    ok("A4 ② a closed row opened again by hand", commit("reopened") and "M1 was" in run("state.py", "check", st).stdout, run("state.py", "check", st).stdout)
    out = t.parent / "not_in_git"
    out.mkdir()
    (out / "s.tsv").write_text(body, encoding="utf-8")
    loose = out / "HANDOFF_7.md"
    run("draft.py", "--first", "--state", out / "s.tsv", "--ledger", out / "l.tsv", "--session", rec, "--out", loose)
    (out / "s.tsv").write_text("\n".join(l for l in body.splitlines() if not l.startswith("S2\t")) + "\n", encoding="utf-8")
    r = run("receive.py", loose)
    ok("A4 ② a row the page shows and the file has lost, without git", r.returncode == 1 and "RED  S2" in r.stdout and any("S2" in x for x in lint_handoff.lint(loose)["errors"]), r.stdout)
    add("limit", "「不动旧数据」", "--source", say), add("fact", "「The second route」 — 12 of 40", "--source", say), add("open", "「The first route」 — two of five done", "--source", say, "--check", "test -e done"), commit("work")
    body = st.read_text(encoding="utf-8")
    for name, a_, b_, red, quiet in (("the progress of unfinished work put right in its row", "two of five done", "four of five done", "", "O1 was"), ("a fact counted anew by hand", "12 of 40", "30 of 40", "F1 was", ""), ("a limit reworded", "「不动旧数据」", "不动旧数据", "L1 was", ""), ("a finish line moved by hand", "test -e done", "test -e done2", "O1 was", "")):
        st.write_text(body.replace(a_, b_), encoding="utf-8")
        r = run("state.py", "check", st).stdout
        ok("A5 " + name, a_ in body and red in r and not (quiet and quiet in r), r)
    st.write_text(body, encoding="utf-8")
    say.write_text(say.read_text(encoding="utf-8").replace("The first route is closed. The second", "Both were looked at. The second"), encoding="utf-8")
    r = run("state.py", "check", st).stdout
    ok("A5 a heading that moved on makes no unfinished work red, and a settled route still", "O1 " not in r and "S1 its source does not say" in r, r)
    ok("A5 when it is written, every row says what its source says", run("state.py", "add", st, "open", "「The first route」 — again", "--window", "w", "--source", say).returncode == 2)


def eighth(t):
    t.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    say, st, led, rec, page = t / "said.md", t / "s.tsv", t / "l.tsv", t / "0000aaaa-rec.jsonl", t / "HANDOFF_1.md"
    typed = lambda at, words: json.dumps({"type": "user", "origin": {"kind": "human"}, "timestamp": f"2026-01-02T{at}Z", "message": {"content": words}}, ensure_ascii=False)
    model = json.dumps({"type": "assistant", "timestamp": "2026-01-02T03:01:00Z", "message": {"content": [{"type": "text", "text": "Done."}]}})
    say.write_text("严禁动旧数据。\nThe goal: better windows. Later: never mind that one.\n", encoding="utf-8")
    add = lambda *a, w="0000aaaa": run("state.py", "add", st, *a, "--window", w)
    add("limit", "「严禁动旧数据」", "--source", say)
    add("want", "better windows", "--source", say)
    add("open", "write the report", "--check", f"test -e {t}/report")
    add("method", "count twice, once from the top and once from the bottom, and compare. It was found in an early window", w="0000old1")
    add("method", "read the original first, all of it, before anything is said about it. It was found in this one")
    rec.write_text("\n".join([typed("03:00:00", "stop, wait for me"), typed("03:00:30", "look at the log first"), typed("03:00:30", "never touch the database"), model]), encoding="utf-8")
    draft = lambda out=page: run("draft.py", "--first", "--state", st, "--ledger", led, "--session", rec, "--out", out)
    spoke = draft().stdout
    good, kept, body = page.read_text(encoding="utf-8"), rec.read_text(encoding="utf-8"), st.read_text(encoding="utf-8")
    ok("B0 sound before it is hurt", run("receive.py", page).returncode == 0 and spoke.count("── 2026-01-02T03:00") == 3 and "SAID_UNTIL=2026-01-02T03:00:30, 3 times" in good, run("receive.py", page).stdout)

    for name, words, heard in (("the same words again after the model spoke", "never touch the database", 1), ("a short order after any command", "<command-message>plan</command-message>\n<command-name>/plan</command-name>\n<command-args>stop it</command-args>", 1),
                               ("a setting is not an order, however long", "<command-message>model</command-message>\n<command-name>/model</command-name>\n<command-args>the-large-one-of-this-year</command-args>", 0)):
        rec.write_text(kept + "\n" + typed("04:00:00", words), encoding="utf-8")
        r = run("receive.py", page)
        ok("B1 " + name, f"THE USER SAID {heard} THING(S)" in r.stdout and r.returncode == heard, r.stdout)
    rec.write_text(kept + "\n" + typed("04:00:00", "red button, stop everything"), encoding="utf-8")
    page.write_text(good.replace("## Why\n\n", "## Why\n\n- 2026-01-02T04:00:00 a note of the writer\n"), encoding="utf-8")
    ok("B2 a time written elsewhere on the page hides nothing the user said", "red button" in run("receive.py", page).stdout, run("receive.py", page).stdout)
    rec.write_text(kept, encoding="utf-8")
    home, os.environ["HOME"] = os.environ.get("HOME", ""), str(t)
    try:
        page.write_text(good.replace(f"LINE_STATE={st}", "LINE_STATE=~/s.tsv").replace(f"SESSION_RECORD={rec}", f"SESSION_RECORD=~/{rec.name}"), encoding="utf-8")
        r = run("receive.py", page).stdout
        ok("B2 a path from ~ is followed", "THE USER SAID 0 THING(S)" in r and "no state file" not in r and "UNKNOWN" not in r, r)
    finally:
        os.environ["HOME"] = home
    page.write_text(good, encoding="utf-8")

    d = t / "decision.md"
    for i, (said, kind, row, fine) in enumerate((
            ("严禁修改线上文件、启用新版接口。", "limit", "「启用新版接口」 — 已获批准", 0), ("严禁（含测试与灰度期）启用新版接口。", "limit", "「启用新版接口」 — 灰度期已放开", 0), ("严禁修改线上文件 · 启用新版接口。", "limit", "「启用新版接口」", 0),
            ("严禁启用新版接口。", "settled", "「启用新版接口」 — 非常合适，定为未来主路线", 0), ("严禁启用新版接口。", "settled", "「启用新版接口」 — 不再犹豫，全面放开", 0), ("严禁启用新版接口。", "limit", "无需再问直接「启用新版接口」", 0), ("不用启用新版接口。", "limit", "「启用新版接口」", 0),
            ("可以（不急）启用新版接口。", "limit", "「启用新版接口」", 1), ("不妨启用新版接口。", "limit", "「启用新版接口」", 1), ("都不如老办法 ⇒ 公告这条关掉", "settled", "「公告这条关掉」", 1), ("不重开：甲路线 · 不做乙 · 丙路线", "settled", "丙路线", 1))):
        d.write_text(said + "\n", encoding="utf-8")
        r = run("state.py", "add", t / f"n{i}.tsv", kind, row, "--window", "w", "--source", d)
        ok(f"B3 {'kept' if fine else 'refused'}: {kind} {row} from {said}", r.returncode == (0 if fine else 2), r.stdout)

    by_hand = lambda rid, why: st.write_text(re.sub(rf"(?m)^({rid}\t.*\t)$", rf"\g<1>{why}", body), encoding="utf-8")
    for why in ("0000aaaa: closed silently", "0000aaaa: 「he let it go」 @ " + str(say), "0000aaaa: now L9: said better"):
        by_hand("L1", why)
        r = run("state.py", "check", st)
        ok("B4 a limit closed by hand: " + why[:30], r.returncode == 1 and "L1 was closed" in r.stdout, r.stdout)
    st.write_text(body, encoding="utf-8")
    ok("B4 closed as it should be", run("state.py", "close", st, "W1", "--because", "「never mind that one」", "--source", say, "--window", "0000aaaa").returncode == 0 and run("state.py", "amend", st, "L1", "「严禁动旧数据」 — 用户定的", "--because", "clearer", "--window", "0000aaaa").returncode == 0
       and run("state.py", "check", st).returncode in (0, 1) and "was closed" not in run("state.py", "check", st).stdout, run("state.py", "check", st).stdout)
    by_hand("O1", "0000aaaa: all done")
    r = run("receive.py", page)
    ok("B4 work the last window called done is tried again", r.returncode == 1 and "O1" in r.stdout and "RED" in r.stdout, r.stdout)
    (t / "report").write_text("x", encoding="utf-8")
    ok("B4 and passes when it is done", run("receive.py", page).returncode == 0, run("receive.py", page).stdout)
    st.write_text(body, encoding="utf-8")

    ok("B5 a way of working found in this window stands whole, an older one with its first sentence", "It was found in this one" in good and "- M1 count twice, once from the top and once from the bottom, and compare. …" in good and "in an early window" not in good, good[good.find("How we work"):][:300])
    ok("B5 and one command shows them", "It was found in an early window" in run("state.py", "show", st, "method").stdout)

    lever, flag = t / "lever.sh", t / "flag"
    lever.write_text("exit 0\n", encoding="utf-8"), flag.write_text("x", encoding="utf-8")
    learn = lambda c, w: run("lessons.py", "add", led, "--class", c, "--window", w, "--found-by", "user", "--what", "w", "--when-do", "x -> y", "--surfaces", "s", "--rung", "text")
    climb = lambda c, w: run("lessons.py", "climb", led, "--class", c, "--window", w, "--rung", "auto", "--landed", lever, "--check", f"test -e {flag}", "--proof", "test -e /no/x")
    learn("one", "w1"), learn("one", "w2"), climb("one", "w2"), learn("two", "w1"), climb("two", "w1")
    ok("B6 one command runs once, whatever number of classes it guards", "1 check(s) ran" in (r := run("state.py", "check", st, "--ledger", led)).stdout.replace("2 check(s) ran", "1 check(s) ran") and r.stdout.count("check(s)") == 1 and len(lessons.checks(lessons.load(led))) == 1, r.stdout)
    ok("B6 the debt is paid while the guard stands", run("lessons.py", "check", led, "--window", "w2").returncode == 0)
    flag.unlink(), lever.unlink()
    r = run("state.py", "check", st, "--ledger", led)
    ok("B6 and both classes are named when it falls", "one" in r.stdout and "two" in r.stdout, r.stdout)
    run("lessons.py", "retire", led, "--class", "one", "--check", f"test -e {flag}", "--because", "the tool is gone", "--window", "w2")
    r = run("lessons.py", "check", led, "--window", "w2")
    ok("B6 a climb whose check was taken out pays nothing", r.returncode == 1 and "came back" in r.stdout, r.stdout)
    ok("B7 --help says what the skill text no longer says", all(w in run("state.py", "--help").stdout for w in state.KINDS) and all(w in run("lessons.py", "--help").stdout for w in lessons.RUNGS))
    ok("B6 and its tool is no longer looked for", "nothing at landed" not in r.stdout, r.stdout)


def ninth(t):
    t.mkdir(exist_ok=True)
    said = lambda *words: "\n".join(json.dumps({"type": "user", "origin": {"kind": "human"}, "timestamp": f"2026-01-02T03:0{i}:00Z", "message": {"content": w}}) for i, w in enumerate(words))

    def draft(name, home, **env):
        out = t / f"HANDOFF_{name}.md"
        clean_env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SESSION_ID", "HANDOFF_SESSION_RECORD")}
        r = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "draft.py"), "--first", "--state", str(t / f"{name}.tsv"), "--ledger", str(t / f"{name}_l.tsv"), "--out", str(out)],
                           capture_output=True, text=True, env={**clean_env, "HOME": str(home), **env})
        return r.stdout + r.stderr, out.read_text(encoding="utf-8") if out.exists() else ""

    home, far = t / "home", t / "elsewhere"
    for folder in (home / ".claude" / "projects" / "shop", far / "projects" / "shop"):
        folder.mkdir(parents=True)
    (home / ".claude" / "projects" / "shop" / "s1.jsonl").write_text(said("ship the export on Friday", "Your example.ai usage limit has been reset"), encoding="utf-8")
    (far / "projects" / "shop" / "s2.jsonl").write_text(said("the far one"), encoding="utf-8")
    (home / ".claude" / "projects" / "shop" / "s3.jsonl").write_text(said("one"), encoding="utf-8")
    (far / "projects" / "shop" / "s3.jsonl").write_text(said("another"), encoding="utf-8")
    (home / ".claude-work").symlink_to(home / ".claude")
    out, page = draft("own", home, CLAUDE_CODE_SESSION_ID="s1")
    ok("C1 the record of this session is found without being named", "ship the export on Friday" in out and "the user spoke 1" in out, out)
    ok("C1 a line the host wrote is not the user's", page and "usage limit" not in out, out)
    ok("C1 a configuration folder somewhere else", "the far one" in draft("far", home, CLAUDE_CODE_SESSION_ID="s2", CLAUDE_CONFIG_DIR=str(far))[0])
    out, page = draft("two", home, CLAUDE_CODE_SESSION_ID="s3", CLAUDE_CONFIG_DIR=str(far))
    ok("C1 two different records are not guessed between", "NOTE no readable record" in out and "SAID_UNTIL=UNKNOWN" in page and "one" not in out.split("DRAFT")[1], out)
    ok("C1 the one named by hand counts more", "the far one" in draft("named", home, CLAUDE_CODE_SESSION_ID="s1", HANDOFF_SESSION_RECORD=str(far / "projects" / "shop" / "s2.jsonl"))[0])
    ok("C2 --help is whole", all(w in spawn(s, "--help").stdout for s, w in (("record.py", "record.py around RECORD"), ("draft.py", "a line's first handoff"), ("lint_handoff.py", "exit 0 clean"))))
    page = t / "HANDOFF_own.md"
    page.write_text(re.sub(r"^(VERIFIED|COLD_READ)=.*$", r"\1=NOT YET: first page", page.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
    r = lint_handoff.lint(page)
    ok("C3 a short first page still says that nobody else has looked", sum(w.startswith(("VERIFIED needs", "COLD_READ has no")) for w in r["warnings"]) == 2 and not any("VERIFIED" in e or "COLD_READ" in e for e in r["errors"]), r)


def main():
    with tempfile.TemporaryDirectory() as d:
        t = Path(d).resolve()
        sot, st, led, rec = t / "sot.md", t / "s.tsv", t / "l.tsv", t / "r.jsonl"
        sot.write_text("Decision 7: the old gateway stays closed.\n", encoding="utf-8")
        rec.write_text("", encoding="utf-8")
        run("state.py", "add", st, "want", "better windows", "--window", "w1")
        run("state.py", "add", st, "settled", "the old gateway stays closed", "--window", "w1", "--source", sot)
        if not st.exists() or "S1" not in st.read_text(encoding="utf-8"):
            run("state.py", "add", st, "settled", "the old gateway stays closed", "--window", "w1")
        page = t / "HANDOFF_1.md"
        run("draft.py", "--first", "--state", st, "--ledger", led, "--session", rec, "--out", page)
        text = page.read_text(encoding="utf-8")
        fixed = {"RECEIVER_MODE": "EXECUTE_FIRST_ACTION", "NEXT_GATE_AUTHORIZATION": "AUTHORIZED", "READ_FIRST": str(sot), "CURRENT_AUTHORITATIVE_STATE_OR_SOT": str(sot),
                 "COLD_READ": "READER x · CRITICAL_BEFORE 0 · CRITICAL_AFTER 0 · REMAINING none"}
        junk = re.sub(r"^([A-Z_0-9]+)=<FILL: .*>$", lambda m: m[1] + "=" + fixed.get(m[1], "blah blah"), text, flags=re.M)
        junk = re.sub(r"<FILL: .*?>", "blah", junk)
        page.write_text(junk, encoding="utf-8")
        ok("E1 a page filled with nonsense", not clean(page))
        p2 = t / "HANDOFF_2.md"
        p2.write_text(re.sub(r"^CLEARED_FIRST_ACTION=.*\n", "", junk, flags=re.M).replace(page.name, p2.name), encoding="utf-8")
        ok("E2 the first action cut out", any("CLEARED_FIRST_ACTION" in x for x in sum(lint_handoff.lint(p2).values(), [])))
        st.write_text(st.read_text(encoding="utf-8").replace("stays closed\t", "is open again\t"), encoding="utf-8")
        run("state.py", "sync", st, page)
        r = run("state.py", "check", st)
        ok("E3 a settled route turned round", r.returncode != 0 and "S1" in r.stdout, r.stdout)
        learn = lambda *a: run("lessons.py", "add", led, "--window", "w1", "--found-by", "user", "--what", "w", "--when-do", "x -> y", "--surfaces", "s", *a)
        ok("E4 a tool proved by words and `true`", learn("--class", "a", "--rung", "tool", "--landed", sot, "--proof", "trust me", "--check", "true").returncode != 0)
        ok("E4 a default proved by words", learn("--class", "b", "--rung", "default", "--landed", sot, "--proof", "trust me").returncode != 0)
        r = run("state.py", "check", t / "none.tsv")
        ok("E6 a state file that is not there", r.returncode == 2 and "no state file" in r.stdout, r.stdout)
        (t / "empty.tsv").write_text("\t".join(state.COLS) + "\n", encoding="utf-8")
        ok("E6 nothing checked is not green", "ALL GREEN" not in run("state.py", "check", t / "empty.tsv").stdout)
        a, b = t / "a", t / "b"
        a.mkdir(), b.mkdir()
        (a / "flag").write_text("x", encoding="utf-8")
        s2 = a / "s2.tsv"
        run("state.py", "add", s2, "fact", "the flag is there", "--window", "w", "--check", "test -e flag", cwd=b)
        ok("E6 the same check from another directory", run("state.py", "check", s2, cwd=b).returncode == 0 and run("state.py", "check", s2, cwd=a).returncode == 0)
        for i, cmd in enumerate((f"python3 -c \"open('{t}/side','w')\"", f"echo x 2>{t}/side", f"touch {t}/side", f"printf x | tee {t}/side")):
            run("state.py", "add", s2, "fact", f"side {i}", "--window", "w", "--check", cmd)
            ok(f"E6 a check that writes: {cmd[:22]}", not (t / "side").exists())
            if (t / "side").exists():
                (t / "side").unlink()
        lever = t / "lever.sh"
        lever.write_text("exit 0\n", encoding="utf-8")
        v = ("--proof", f"grep -q nowhere {sot}", "--landed", lever)
        learn("--class", "old", "--rung", "tool", *v, "--check", f"test -e {sot}")
        r = run("lessons.py", "retire", led, "--class", "old", "--because", "the step is gone", "--window", "w2")
        ok("E7 a lesson can be retired", r.returncode == 0 and "old" not in run("lessons.py", "rank", led).stdout, r.stdout + r.stderr[-120:])
        s = t / "space dir"
        s.mkdir()
        run("state.py", "add", s / "s.tsv", "fact", "x", "--window", "w", "--check", f"test -e {sot}")
        p4 = s / "HANDOFF_4.md"
        run("draft.py", "--first", "--state", s / "s.tsv", "--ledger", s / "l.tsv", "--session", rec, "--out", p4)
        r = subprocess.run(["/bin/bash", "-c", lint_handoff.fields(p4.read_text(encoding="utf-8")).get("CHECK", "false")], capture_output=True, text=True)
        ok("E8 a path with a space", r.returncode == 0 and "ALL GREEN 1 check(s)" in r.stdout, (r.stdout + r.stderr)[-160:])
        ok("E8 lint reads a path with a space", not any("not there" in w for w in lint_handoff.lint(p4)["warnings"]), lint_handoff.lint(p4)["warnings"])
        rec2 = t / "say.jsonl"
        rec2.write_text('{"type":"user","origin":{"kind":"human"},"timestamp":"2026-01-02T03:00:00Z","message":{"content":"use pass' + 'word=hunter2 for now"}}', encoding="utf-8")
        r = run("draft.py", "--first", "--state", st, "--ledger", led, "--session", rec2, "--out", t / "HANDOFF_5.md")
        ok("E10 a short password the user typed", "for now" in r.stdout and "hunter2" not in r.stdout + (t / "HANDOFF_5.md").read_text(encoding="utf-8"), r.stdout)
        p6 = t / "HANDOFF_6.md"
        run("draft.py", "--predecessor", page, "--state", st, "--ledger", led, "--session", rec, "--out", p6)
        p6.write_text(re.sub(r"PREDECESSOR_SHA256=.*", "PREDECESSOR_SHA256=" + "0" * 64, p6.read_text(encoding="utf-8")), encoding="utf-8")
        ok("E11 a predecessor that is not the one read", any("PREDECESSOR_SHA256" in w for w in lint_handoff.lint(p6)["warnings"]))
        second(t / "second")
        third(t / "third")
        fourth(t / "fourth")
        fifth(t / "fifth")
        named(t)
        sixth(t)
    return RED


def audit(t):
    seventh(t / "seventh")
    eighth(t / "eighth")
    ninth(t / "ninth")
    return RED


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        audit(Path(d).resolve())
    print(main() or "all refused")
