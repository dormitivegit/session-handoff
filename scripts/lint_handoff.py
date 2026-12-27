#!/usr/bin/env python3
"""Refuse a handoff that would hurt its receiver. Few checks, each for a harm that happened. Where a machine can find out whether
something is true, it is run or looked up; where it cannot, the page has to name who looked.

  lint_handoff.py PAGE [--json]        exit 0 clean · 1 findings

ERROR  a credential · a slot nobody filled · a field missing that the receiver cannot do without · a row of the state file that was deleted
       or edited in place, or does not say what its source says · words of the user that the record does not have
WARN   DONE_WHEN is not a command that fails now · a named file is not there · the page shows an older state · a time the user spoke that leads to no row, file or ledger entry · a relapse that did
       not climb · nobody else ran the work or read the page · another predecessor than the one named · the opening names another file
It cannot judge whether what is written is any good. The two helpers in SKILL.md do that, and then the next window.
Other callers use lint(path) -> {"errors": [...], "warnings": [...]}, which runs nothing the page names. Receipts and other Markdown get only the first two errors."""
import argparse
import contextlib
import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lessons
import state

CARRIER_VERSION = "3.0.15"
SECRETS = [re.compile(x) for x in (
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", r"\bAKIA[0-9A-Z]{16}\b", r"\bgh[pousr]_[A-Za-z0-9]{20,}\b", r"\bsk-[A-Za-z0-9_-]{20,}\b",
    r"(?i)\b(?:access[_-]?token|auth[_-]?token|api[_-]?key|secret[_-]?key|client[_-]?secret)\s*[:=]\s*[\"']?[A-Za-z0-9_./+\-=]{8,}",
    r"(?i)(?:\b(?:password|passwd|pwd)|密码|口令)\s*[:=：是]\s*[\"']?(?![<$*{(/~])[!-~]{5,}", r"(?i)\b(?:set-)?cookie[:]\s*\S{12,}",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", r"://[^/\s:@]{1,64}:[^/\s@]{3,}@",
    r"(?i)\bbearer[ \t]+[A-Za-z0-9._~+/=-]{20,}", r"(?i)https?://hooks\.[a-z0-9.-]+/services/[A-Za-z0-9/_-]{16,}")]
KEY = re.compile(r"\s*([A-Z][A-Z0-9_]{3,})\s*=(.*)$")
UNSET = re.compile(r"\s*(?:<(?!REDACTED|redacted|已脱敏)[^<>]{1,160}>|TBD|TODO|FIXME|待补|待定|待裁|未定)\s*")
CLOSED_SETS = {"RECEIVER_MODE": ("EXECUTE_FIRST_ACTION", "AWAIT_USER_DECISION"), "NEXT_GATE_AUTHORIZATION": ("AUTHORIZED", "NOT_AUTHORIZED", "USER_DECISION_REQUIRED")}
KERNEL = ("WORKSTREAM_OR_PROJECT", "CURRENT_POSITION", "CURRENT_AUTHORITATIVE_STATE_OR_SOT", "CLEARED_FIRST_ACTION", "NEXT_GATE", "FINAL_AUTHORITY", *CLOSED_SETS)
PAGE_ONLY = ("CHECK", "READ_FIRST", "DONE_WHEN", "LOOKS_RIGHT_BUT_WRONG_IF", "STOP_IF", "SESSION_RECORD", "LINE_STATE", "LESSON_LEDGER", "VERIFIED", "COLD_READ")
WHOLE = ("SESSION_RECORD", "LINE_STATE", "LESSON_LEDGER", "PREDECESSOR_HANDOFF_ID")
PATHS_IN = ("CURRENT_AUTHORITATIVE_STATE_OR_SOT", "READ_FIRST", "CLEARED_FIRST_ACTION", "VERIFIED")
PATH = re.compile(r"`((?:~|\$SKILL_ROOT)?/[^`\n]+)`|(?<![\w/$~.`])((?:~|\$SKILL_ROOT)?/[^\s`'\"，。；：、（）「」《》()|<>*]+)")
RECEIPT = re.compile(r"receipt|receiver_outcome|回执", re.I)


def outside(value, legal):
    said = re.findall(r"\w+", re.split(r"[（(—;；,，。·\n]", value)[0], re.A)
    return not said or said[0] not in legal or len(set(said) & set(legal)) > 1


SPOKE = re.compile(r"→\s*(decision|missing|nothing)\b\s*:?\s*(.*)$")
ROOT = Path(__file__).resolve().parent.parent


def redact(text):
    for rx in SECRETS:
        text = rx.sub("[redacted]", text)
    return text


def fields(text):
    out, key = {}, None
    for l in text.splitlines():
        m = KEY.match(l)
        if m:
            key = m[1]
            out[key] = (out[key] + "\n" if key in out else "") + m[2].strip()
        elif l.lstrip().startswith(("#", "```", "~~~", "<!--")):
            key = None
        elif key:
            out[key] += "\n" + l.strip()
    return {k: v.strip() for k, v in out.items()}


def open_slots(lines, page):
    out = []
    for n, l in enumerate(lines, 1):
        m = KEY.match(l) if page else None
        after = lines[n].strip() if n < len(lines) else ""
        if "<FILL: " in re.sub(r"`[^`\n]*`", "", l) or m and (UNSET.fullmatch(m[2]) or not m[2].strip() and (not after or KEY.match(after) or after.startswith(("```", "#")))):
            out.append(n)
    return out


def paths(value):
    out = []
    for m in PATH.finditer(value):
        p = (m[1] or m[2]).rstrip(".:;,")
        p = re.sub(r"(?::\d+(?:-\d+)?|#[^/]*)$", "", p)
        if not m[1] or not re.search(r"\s-", p):
            out.append((p, bool(re.match(r"`?\s*[（(]\s*(?:new|新)", value[m.end():]))))
    return out


def on_disk(p):
    return os.path.exists(os.path.expanduser(p.replace("$SKILL_ROOT", str(ROOT))))


def ledger_of(value):
    m = re.match(r"(.+?)\s+window=(\S+)\s*$", value)
    return (os.path.expanduser(m[1].strip("`")), m[2]) if m else ("", "")


def lint(path, run=False):
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    errors, warnings, lines = [], [], text.splitlines()
    if not text.strip():
        errors.append("the file is empty")
    for n, l in enumerate(lines, 1):
        errors += [f"possible exposed secret detected at line {n}, column {m.start() + 1}" for rx in SECRETS for m in rx.finditer(l)]
    f = fields(text)
    page = path.suffix == ".md" and ("STATE:BEGIN" in text or not RECEIPT.search(path.name) and (sum(k in f for k in KERNEL) >= 2 or bool(re.search(r"handoff|交接件", path.name, re.I)) and any(k in f for k in KERNEL)))
    empty = open_slots(lines, page)
    if empty:
        errors.append(f"unresolved placeholder detected: {len(empty)} slot(s) nobody filled (line {', '.join(map(str, empty[:12]))})")
    if page:
        now = "LINE_STATE" in f or "STATE:BEGIN" in text
        lacking = [f"{k} is missing: the receiver cannot start safely without it" for k in KERNEL + (PAGE_ONLY if now else ()) if not f.get(k)]
        (errors if now else warnings).extend(lacking)
        warnings += [f"{k}={f[k][:30]} is not one of {' / '.join(v)}" for k, v in CLOSED_SETS.items() if f.get(k) and not f[k].startswith("<") and outside(f[k], v)]
        rows_at, record = place(f, "LINE_STATE"), place(f, "SESSION_RECORD")
        with contextlib.suppress(OSError, ValueError):
            errors += [f"{a}: {b}" for a, b in changed(text, matched(text, record)[1] if now and os.path.isfile(record) else [], rows_at)]
        with contextlib.suppress(OSError, ValueError):
            errors += ["state file: " + p for p in state.problems(state.load(rows_at), rows_at)] if now else []
        warnings += page_problems(path, text, f, run) if now else ["no LINE_STATE: this page was copied by hand. draft.py builds it from the line's state file and imports the old trail once"]
    return {"errors": errors, "warnings": warnings}


def page_problems(path, text, f, run):
    get = lambda k: f.get(k, "")
    out = [f"{k} names {p}, which is not there" + (" (write (new) after a file still to be made)" if k == "CLEARED_FIRST_ACTION" else "") for k in PATHS_IN for p, new in dict.fromkeys(paths(get(k))) if not new and not on_disk(p)]
    where = {k: place(f, k) for k in WHOLE}
    where["LESSON_LEDGER"], window = ledger_of(get("LESSON_LEDGER"))
    out += [f"{k} names {where[k] or get(k)}, which is not there" for k in WHOLE if get(k) not in ("", "NONE") and not os.path.isfile(where[k])]
    here = state.home(where["LINE_STATE"]) if os.path.isfile(where["LINE_STATE"]) else "."
    if get("READ_FIRST") and paths(get("READ_FIRST")) and len(PATH.sub("", get("READ_FIRST")).strip(" ;·,，；。")) < 8 * len(paths(get("READ_FIRST"))):
        out.append("READ_FIRST says where but not what to take from it: a bare path goes unread")
    if get("DONE_WHEN"):
        cmd = re.search(r"`([^`\n]+)`", get("DONE_WHEN"))
        if not cmd and not re.match(r"USER\s*:\s*\S.{7,}", get("DONE_WHEN"), re.S):
            out.append("DONE_WHEN is neither a `command` nor USER: what the user will see")
        elif cmd and run:
            (_, code, last), = state.run_checks([("", cmd[1])], here)
            if state.TRIVIAL.fullmatch(cmd[1]) or not code or code in (126, 127):
                out.append("DONE_WHEN has to be a command that fails now and passes when the work is done; this one " + ("says nothing about the work" if state.TRIVIAL.fullmatch(cmd[1]) else "passes already" if not code else f"does not run: {last}"))
    if get("VERIFIED") and not re.match(r"NOT_APPLICABLE\s*:\s*\S.{19,}", get("VERIFIED"), re.S):
        report = next((p for p, _ in paths(get("VERIFIED")) if on_disk(p)), None)
        if not report or os.path.abspath(report) == os.path.abspath(path) or not re.search(r"planted \d+\W+found \d+\W+findings \d+", get("VERIFIED")):
            out.append("VERIFIED needs the reviewer's own report and `planted n · found n · findings n`, or NOT_APPLICABLE: why there was nothing to run")
    left = re.search(r"CRITICAL_AFTER\s+(\d+)", get("COLD_READ"))
    if get("COLD_READ") and not left and not re.search(r"(?i)refused|denied|拒绝", get("COLD_READ")):
        out.append("COLD_READ has no CRITICAL_AFTER n: send the page to a reader without context now (assets/cold-read-probe.md); only a refused spawn, quoted, excuses it")
    elif left and int(left[1]):
        out.append(f"{left[1]} gap(s) a cold reader could not resolve remain")
    why = re.search(r"^## Why[ \t]*\n(.*?)(?=^## )", text, re.S | re.M)
    if not why or len("".join(why[1].split())) < 40:
        out.append("## Why is missing or says nothing: the reasons are what the record does not hand over")
    rows, taught = [], set()
    try:
        rows = state.load(where["LINE_STATE"])
        if state.sync(text, rows) != text:
            out.append("the state block is not what the state file says now: run state.py sync, never edit the block")
        if not any(r["kind"] == "want" and not r["closed"] for r in rows):
            out.append("the state file has no want row: the next window will not know what the user is after")
    except (OSError, ValueError, IndexError) as exc:
        out.append(f"LINE_STATE cannot be used: {exc}")
    if not window:
        out.append("LESSON_LEDGER needs a path and window=ID")
    elif os.path.isfile(where["LESSON_LEDGER"]):
        try:
            ledger = lessons.load(where["LESSON_LEDGER"])
            taught = {r["class"] for r in ledger if r["window"] == window}
            out += ["ledger: " + b for b in lessons.check(ledger, window)]
        except (OSError, ValueError) as exc:
            out.append(f"LESSON_LEDGER cannot be used: {exc}")
    out += spoken(path, text, where["SESSION_RECORD"], {r["id"] for r in rows}, taught)
    if get("PREDECESSOR_HANDOFF_ID") not in ("", "NONE") and os.path.isfile(where["PREDECESSOR_HANDOFF_ID"]) and get("PREDECESSOR_SHA256") != hashlib.sha256(Path(where["PREDECESSOR_HANDOFF_ID"]).read_bytes()).hexdigest():
        out.append("PREDECESSOR_SHA256 is not that of the named predecessor: it changed, or another one was read")
    if get("CHECK") and not ("receive.py" in get("CHECK") and path.name in get("CHECK")):
        out.append("CHECK does not run receive.py on this page: the receiver would miss what was said after it")
    opening = text[text.rfind("```text"):].split("\n", 1)[-1].split("\n```")[0]
    try:
        sent = next((w for w in shlex.split(get("CHECK")) if os.path.basename(w) == path.name), "")
    except ValueError:
        sent = ""
    if sent and not os.path.isfile(sent):
        out.append(f"the receiver is sent to {sent}, which is not there: CHECK and the opening need the path the page has now")
    elif sent and path.name in opening and sent not in opening:
        out.append(f"the opening gives another path than CHECK: {sent}")
    if path.name not in opening:
        out.append("the opening does not name this file")
    goal = opening.startswith("/goal ")
    if "/goal" in text and goal == get("RECEIVER_MODE").startswith("AWAIT"):
        out.append("the opening starts a /goal although the receiver has to wait for the user" if goal else "the opening lost its /goal: the receiver may stop with work left")
    if goal and len(opening) > 4000:
        out.append(f"the opening has {len(opening)} characters, /goal takes 4000")
    return out


def place(f, key):
    return os.path.expanduser(f.get(key, "").strip("`"))


def matched(text, record):
    import record as records
    left, late = bullets(text), []
    for (at, short), (_, whole) in zip(records.read_session(record)[0], records.read_session(record, whole=True)[0]):
        line = next((l for l in left if l.startswith(f"- {at} 「{records.quote(short)}」")), None)
        left.remove(line) if line else late.append((at, whole))
    return late, left


def changed(text, odd, state_path):
    out, block = [(l[2:60], "the record does not have these words at this time: draft again, never edit what the user said") for l in odd], re.search(r"<!-- STATE:BEGIN.*?STATE:END -->", text, re.S)
    if block and os.path.isfile(state_path):
        have = {r["id"] for r in state.load(state_path)}
        out += [(i, "the page shows this row and the state file has lost it") for i in re.findall(r"^- ([A-Z]\d+) ", block[0], re.M) if i not in have]
    return out


def bullets(text):
    part = re.search(r"^## Why the user had to speak[ \t]*\n(.*?)(?=^## )", text, re.S | re.M)
    return [l for l in (part[1] if part else "").splitlines() if l.startswith("- ")]


def spoken(path, text, record, ids, taught):
    out, answers = [], bullets(text)
    for l in answers:
        m = SPOKE.search(l)
        what = m[2].strip() if m else ""
        if not m:
            out.append(f"no answer to 「{l[2:50]}…」: write decision, missing or nothing")
        elif m[1] == "decision" and not any(t in ids for t in re.findall(r"\b[A-Z]\d+\b", what)) and not any(on_disk(p) for p, _ in paths(what)):
            out.append(f"decision that no row or file holds: {what[:60] or l[2:50]}")
        elif m[1] == "missing" and not any(c in what.casefold() for c in taught):
            out.append(f"missing, but this window's ledger has no such row: {what[:60] or l[2:50]}")
        elif m[1] == "nothing" and len(state.norm(what)) < 3:
            out.append(f"nothing, but not why: {l[2:50]}")
    if os.path.isfile(record):
        import record as records
        said, _, _, helpers = records.read_session(record)
        if len(said) > len(answers):
            out.append(f"the user spoke {len(said)} time(s), the page answers {len(answers)}: draft again or add the missing ones")
        if not any(path.name in h for h in helpers) and not re.search(r"(?i)refused|denied|拒绝", fields(text).get("COLD_READ", "")):
            out.append("the record shows no helper that was given this page: the cold read has not happened")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("page", type=Path)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if not a.page.is_file():
        print("ERROR no such file:", a.page)
        return 2
    r = lint(a.page, run=True)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print("\n".join(["ERROR: " + e for e in r["errors"]] + ["WARN: " + w for w in r["warnings"]]) or "NOTHING FOUND: no harm a machine can see. Whether it helps, only the next window shows")
    return bool(r["errors"] or r["warnings"])


if __name__ == "__main__":
    sys.exit(main())
