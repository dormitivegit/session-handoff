#!/usr/bin/env python3
"""One state file per line of work. A handoff shows its open rows; nobody copies them by hand.

  state.py add   STATE KIND TEXT --window W [--source FILE] [--check CMD]
  state.py amend STATE ID TEXT --because REASON --window W [--source FILE] [--check CMD]     closes the old row, adds the new one
  state.py close STATE ID --because REASON --window W [--source FILE]     what was decided, or fails its check: only with 「words」 and their
                                       file. Unfinished work without a check: with the file that shows it is done
                                       W is the first eight characters of the name of the session record
  state.py show  STATE [ID|KIND]       the open rows, or one row whole, or every open row of a kind
  state.py sync  STATE PAGE            refresh the block between STATE:BEGIN and STATE:END in a handoff
  state.py check STATE [--ledger L]    compare every row with its source and run every check. Last line: ALL GREEN, NOTHING RAN (words agree,
                                       no check ran), NOTHING CHECKED, or RED

STATE is a UTF-8 TSV with the columns: id kind text source check since closed
  want      what the user is after and what we do because of it. Only the user's words close it, or, once the rule stands in a file of rules that
            every window here loads by itself, its 「words」 there and that file
  limit     what may be done, what needs the user, what is off limits, what would reopen a settled route
  fact      what holds now and the next window will rely on
  open      unfinished work: what is missing, what would finish it
  settled   a route not to reopen
  method    a way of working that proved itself
  source    the file that decides. want, limit and settled need one: their words must be found in it, today and at every later check, so a
            row cannot quietly come to say something else. With 「quotes」 each quote is looked up, otherwise the text before " — "; after
            that comes your own note. An open row is compared once, when it is written: unfinished work moves on, and so do its files
  check     one shell command, run in the directory of STATE. Exit 0 = the row still holds; for an open row it is the other way round:
            it fails now and passes once the work is done, and then the row says READY by itself. No login, no service,
            the same answer twice, seconds, and seen to fail once. It is
            trusted code: obvious writers are refused, but nothing here can prove that a command changes nothing
A row is closed or amended and stays in the file. Reported, however many commits ago: a row that was deleted or edited in place, a quote whose
source says those words only to refuse them. Only the words of an open row may be put right in place; its check may not (amend tries the new one first)."""
import argparse
import contextlib
import csv
import fcntl
import functools
import hashlib
import os
import re
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

COLS = ["id", "kind", "text", "source", "check", "since", "closed"]
KINDS = {"want": "What the work has to reach, and the rule that follows", "limit": "Limits", "fact": "What holds now", "open": "Unfinished", "settled": "Settled, do not reopen", "method": "How we work"}
SOURCED = ("want", "limit", "settled")
BEGIN, END = re.compile(r"<!-- STATE:BEGIN sha256=([0-9a-f]{12}|new) -->"), "<!-- STATE:END -->"
CHANGES = re.compile(r"(?:^|[;&|(`]|\$\(|\b(?:xargs|env|time|nohup|exec|then|do)\s)\s*(?:/\S*/)?(?:sudo|rm|mv|cp|dd|ln|tee|touch|mkdir|rmdir|truncate|install|chmod|chown|kill|pkill|curl|wget|ssh|scp|rsync)\s"
                     r"|(?:^|[;&|(]\s*)git\s+(?:-[Cc]\s+\S+\s+|--?\S+\s+)*(?:push|commit|reset|clean|checkout|switch|restore|stash|rebase|add|merge|tag|rm|mv)\b"
                     r"|(?:^|[^<>&\d\w=-])\d?>>?\s*(?!/dev/null|&\d)[^\s>&=]|(?<![&>|])&(?![&>])|-delete\b|\bsed\s+(?:-\w+\s+)*-i")
WRITER = re.compile(r"open\([^)]*,\s*(?:mode=)?\\?['\"][wax]|\.(?:write_text|write_bytes|unlink|rmdir|touch|mkdir)\(|os\.(?:remove|unlink|rename|replace|makedirs|mkdir|system)\(|shutil\.|subprocess|-e\s+.*unlink")
TRIVIAL = re.compile(r"\s*(?:true|false|:|exit(?:\s+\d+)?|echo\b[^|;&]*|printf\b[^|;&]*|(?:test|\[)\s+(?:-n\s+)?['\"]?\w*['\"]?\s*\]?|(?:test|\[)\s+(\S+)\s*(?:=|==|-eq)\s*\1\s*\]?)\s*")
SHELL = re.compile(r"\b(?:ba|z|da|k)?sh\s+(?:-\w+\s+)*-\w*c\b|\beval\b")
LIMIT, LONG, NAME, WHOLE = 60, 300, 60, ("limit", "settled")
SENTENCE = re.compile(r"[。；！？]|[.;!?](?=\s|$)")
NO = re.compile(r"[不没沒無无禁勿未非别莫否]|停止|取消|拒绝|暂停|反对|n['’]t\b|\b(?:not?|never|cannot|without|neither|nor|stop|refuse\w*|forb[ia]\w*|prohibit\w*)\b", re.I)
YES = re.compile(r"特别|分别|级别|类别|区别|个别|非常|未来|无论|差不多|[是能可会]否|不[仅但只过断同妨难少久]|not only", re.I)
LEAVE = re.compile(r"无需|不必|不用|不再(?:讨论|问|犹豫)")
AFTER = re.compile(r"[^\W_]{0,4}?(?:不允许|不行|不可|不准|不许|禁止)|\s*(?:is|are|was|were)\s+(?:not|never|forbidden|prohibited)\b", re.I)
BREAK = re.compile(r"[，。；！？,;!?\n」』”\]|⇒→]|[.]\s")


def clean(s):
    return " ".join(str(s).split())


def line(s):
    return re.sub(r"[\t\r\n]+", " ", str(s)).strip()


def norm(s):
    return re.sub(r"[\W_]+", "", s).casefold()


@contextlib.contextmanager
def locked(path):
    fd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def put(path, text):
    tmp = f"{path}.{os.getpid()}.new"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def parse(lines, path=""):
    rows = list(csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE))
    if rows and [c for c in COLS if c not in rows[0]]:
        raise ValueError(f"{path}: the header must be: " + " ".join(COLS))
    return [{c: (r.get(c) or "") for c in COLS} for r in rows]


def load(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return parse(fh, path)


def save(path, rows):
    put(path, "\t".join(COLS) + "\n" + "".join("\t".join((line if c == "check" else clean)(r[c]) for c in COLS) + "\n" for r in rows))


@functools.lru_cache(maxsize=16)
def _read(path, _stamp):
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    if path.endswith(".jsonl"):
        text = re.sub(r"\\[ntr\"\\/]", lambda m: "\n" if m[0] == "\\n" else " ", text)
    return text, norm(text)


def read(path):
    path = os.path.expanduser(path)
    return _read(path, os.stat(path).st_mtime_ns)


def refuses(before, strict=False, row=False):
    clause = BREAK.split(re.sub(r"（[^（）]*）|\([^()]*\)", " ", before))[-1]
    clause = YES.sub(" ", LEAVE.sub(" ", clause) if row else clause)
    return bool(NO.search(clause if strict else re.split("[:：·]", clause)[-1]))


def turned_round(quote, before, source, strict):
    text = read(source)[0]
    said = [refuses(text[max(0, m.start() - 80):m.start()], strict) or bool(AFTER.match(text[m.end():m.end() + 30])) for m in re.finditer(r"[\W_]*".join(map(re.escape, norm(quote))), text, re.I)]
    return bool(said) and all(said) and not refuses(before, strict, row=True)


def missing(source):
    return "" if os.path.isfile(os.path.expanduser(source)) else f"its source is not there: {source}"


def unsourced(text, source, kind=""):
    if missing(source):
        return missing(source)
    said = [(m[1], text[:m.start()]) for m in re.finditer(r"「([^」]+)」", text) if norm(m[1])] or [(text.split(" — ")[0], "")]
    lost = [q for q, _ in said if norm(q) not in read(source)[1]]
    if lost:
        return f"its source does not say 「{lost[0][:60]}」: {source}"
    cut = [q for q, before in said if norm(q) and turned_round(q, before, source, kind != "settled")]
    return f"its source refuses 「{cut[0][:60]}」 and the row leaves that out: quote the refusal too: {source}" if cut else ""


def ended(r, ids):
    now, words = re.match(r"\S+: now ([A-Z]\d+): ", r["closed"]), re.match(r"\S+: (.*「.+」.*) @ (.+)$", r["closed"])
    if now:
        return "" if now[1] in ids and now[1][0] == r["id"][0] else f"{now[1]}, which is to take its place, is not there"
    return unsourced(words[1], words[2]) if words else "no decision ends it: use close, with the 「words」 that do and their file"


def in_git(folder):
    return any(os.path.exists(os.path.join(p, ".git")) for p in [folder, *map(str, Path(folder).parents)])


def clean_env():
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "PYTHONDONTWRITEBYTECODE": "1"}


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, errors="replace", env=clean_env())


def rewritten(path, rows):
    folder, name = os.path.split(os.path.abspath(path))
    if not in_git(folder):
        return []
    now, first, shut, out = {r["id"]: r for r in rows}, {}, set(), []
    for l in git(folder, "log", "-p", "--no-color", "--no-ext-diff", "--no-textconv", "--format=", "--", name).stdout.split("\n"):
        cells = l[1:].split("\t")
        if l[:1] == "+" and len(cells) == len(COLS) and cells[1] in KINDS:
            old = first[cells[0]] = dict(zip(COLS, cells))
            if old["closed"].strip():
                shut.add(old["id"])
    for rid, old in first.items():
        new = now.get(rid)
        if not new:
            out.append(f"{rid} was deleted, a commit still has it: put it back and close it with a reason")
            continue
        fixed = ("kind", "check") if old["kind"] == "open" else ("kind", "check", "text", "source")
        lost = [c for c in fixed if new[c] != old[c]] + ["closed"] * (rid in shut and not new["closed"])
        if lost:
            out.append(f"{rid} was edited in place ({', '.join(lost)}), a commit says it otherwise: put that back and use amend")
    return out


def problems(rows, path=""):
    out = rewritten(path, rows) if path else []
    for kind in KINDS:
        nums = [int(r["id"][1:]) for r in rows if r["kind"] == kind and r["id"][1:].isdigit()]
        lost = sorted(set(range(1, max(nums, default=0) + 1)) - set(nums))
        if lost:
            out.append(f"{kind} row(s) {', '.join(kind[0].upper() + str(n) for n in lost)} deleted instead of closed with a reason")
        if len(nums) != len(set(nums)):
            out.append(f"{kind}: the same number twice")
    for r in rows:
        if r["kind"] not in KINDS or not r["text"]:
            out.append(f"{r['id'] or '(no id)'}: kind must be one of {'/'.join(KINDS)} and text must not be empty")
        elif END in r["text"] or BEGIN.search(r["text"]):
            out.append(f"{r['id']}: its text would end the block on the page")
        elif not r["closed"] and r["kind"] in SOURCED and not r["source"]:
            out.append(f"{r['id']} names no source: write the decision where it belongs, then point to it")
        elif not r["closed"] and r["source"] and (why := unsourced(r["text"], r["source"], r["kind"]) if r["kind"] != "open" or not path else missing(r["source"])):
            out.append(f"{r['id']} {why}")
        elif r["closed"] and r["kind"] in SOURCED and (why := ended(r, {x["id"] for x in rows})):
            out.append(f"{r['id']} was closed by hand: {why}")
    return out


def add(rows, kind, text, window, check="", source=""):
    row = {"id": kind[0].upper() + str(max([int(r["id"][1:]) for r in rows if r["kind"] == kind and r["id"][1:].isdigit()], default=0) + 1), "kind": kind, "text": clean(text), "source": source and os.path.abspath(os.path.expanduser(source)),
           "check": line(check), "since": window, "closed": ""}
    bad = [p for p in problems([row]) if "deleted instead" not in p]
    if bad:
        raise ValueError("; ".join(bad))
    rows.append(row)
    return row


def close(rows, rid, because, window, source="", now="", cwd="."):
    row = next((r for r in rows if r["id"] == rid and not r["closed"]), None)
    if not row or len(norm(because)) < 3:
        raise ValueError(f"{rid}: no such open row" if not row else "closing needs a reason")
    held = {"want": "only the user ends a want", "settled": "a decision ends only by another", "limit": "a decision ends only by another"}.get(row["kind"], "")
    if row["kind"] == "open" and row["check"]:
        (_, code, last), = run_checks([("", row["check"])], cwd)
        held = f"it is not finished, its check gives exit {code}: {last}" if code else ""
    if held and (row["kind"] == "want" or not now):
        why = unsourced(because, source) if source and "「" in because else "put the words that end it in 「」 and the file they are in after --source"
        if why:
            raise ValueError(f"{held}. {why}")
    elif row["kind"] == "open" and not row["check"] and not now and not os.path.isfile(os.path.expanduser(source)):
        raise ValueError("it has no check: name the file that shows it is done, or where the user dropped it, with --source")
    because += f" @ {os.path.abspath(os.path.expanduser(source))}" if source else ""
    because = f"now {now}: {because}" if now else because
    row["closed"] = f"{window}: {clean(because)}"
    return row


def mark(r):
    if r["kind"] == "open":
        return " (its check says when it is done)" if r["check"] else ""
    return "" if r["kind"] != "fact" else " (has a check)" if r["check"] else " (not verified)"


def told(r):
    m = None if r["kind"] in WHOLE else re.match(r"(?:「[^」]*」(?:（[^）]*）)?\s*)+(?:—+|[:：])\s*(\S.*)", r["text"], re.S)
    return m[1] if m else r["text"]


def begins(r):
    text = told(r)
    end = min(next((m.end() for m in SENTENCE.finditer(text) if m.end() >= NAME // 3), len(text)), 3 * NAME)
    return text if len(text) <= NAME or r["kind"] in WHOLE or end == len(text) else text[:end].rstrip() + " …"


def show(rows, window=""):
    out = []
    for kind, title in KINDS.items():
        live = [r for r in rows if r["kind"] == kind and not r["closed"]]
        if live:
            out += ["", f"**{title}**", ""]
        for r in live:
            text = told(r)
            if window and r["since"] != window:
                text = begins(r)
            elif kind in ("open", "method") and len(text) > LONG:
                text = text[:LONG] + f" … (whole: show {r['id']})"
            out.append(f"- {r['id']} " + text + mark(r))
    gone = [r for r in rows if window and re.match(re.escape(window) + r": (?!now [A-Z]\d+: )", r["closed"])]
    if gone:
        out += ["", "**Closed in this window**", "", *(f"- {r['id']} {r['text'][:40]} — {r['closed'][len(window) + 2:]}" for r in gone)]
    return "\n".join(out[1:]) or "nothing recorded"


def block(rows, window=""):
    body = show(rows, window)
    return f"<!-- STATE:BEGIN sha256={hashlib.sha256(body.encode()).hexdigest()[:12]} -->\n{body}\n{END}"


def sync(text, rows):
    m = BEGIN.search(text)
    if not m or END not in text[m.end():]:
        raise ValueError("the page has no STATE:BEGIN … STATE:END block")
    mine = re.search(r"^LESSON_LEDGER=.*\bwindow=(\S+)", text, re.M)
    return text[:m.start()] + block(rows, mine[1] if mine else "") + text[text.index(END, m.end()) + len(END):]


def refused(cmd):
    bare = re.sub(r"'[^']*'|\"[^\"$`]*\"", "''", cmd)
    if SHELL.search(bare):
        bare = re.sub(r"['\"]", ";", cmd)
    return "it would change something, or go on after it answered" if CHANGES.search(bare) or WRITER.search(cmd) else ""


def run_checks(jobs, cwd="."):
    def one(job):
        name, cmd = job
        if refused(cmd):
            return name, 126, "refused: " + refused(cmd)
        r = subprocess.Popen(["/bin/bash", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, errors="replace", cwd=cwd, env=clean_env(), start_new_session=True)
        try:
            said = r.communicate(timeout=LIMIT)[0]
        except subprocess.TimeoutExpired:
            return name, 126, f"no answer in {LIMIT} s"
        finally:
            with contextlib.suppress(OSError):
                os.killpg(r.pid, signal.SIGKILL)
            r.wait()
        return name, r.returncode, (said.strip().splitlines() or ["no output"])[-1][:160]
    with ThreadPoolExecutor(6) as pool:
        return list(pool.map(one, jobs))


def home(path):
    return os.path.dirname(os.path.abspath(path))


def checked(path, rows, ledger=None, window=""):
    held = [r for r in rows if r["check"] and (not r["closed"] or window and r["kind"] == "open" and r["closed"].startswith(window + ": ") and not re.search(r": now [A-Z]\d+: |「.+」.* @ ", r["closed"]))]
    red, ready = [("the state file", p) for p in problems(rows, path)], []
    for r, (n, c, last) in zip(held, run_checks([(f"{r['id']} {r['text'][:80]}", r["check"]) for r in held], home(path))):
        if r["closed"]:
            red += [(n, f"was closed as done and its check gives exit {c}: {last}")] if c else []
        elif r["kind"] == "open" and not c:
            ready.append(n)
        elif c in (126, 127) or c and r["kind"] != "open":
            red.append((n, f"exit {c}: {last}"))
    ran, agree = len(held), sum(bool(r["source"]) and r["kind"] != "open" and not r["closed"] for r in rows)
    if ledger:
        import lessons
        jobs = [(f"lesson {c}", cmd) for c, cmd in lessons.checks(lessons.load(ledger))]
        ran += len(jobs)
        red += [(n, f"exit {c}: {last} (mend the guard; if it is gone for good: lessons.py retire --check, with the reason)") for n, c, last in run_checks(jobs, home(ledger)) if c]
    return red, ready, ran, agree


def report(path, ledger=None, more=(), window=""):
    try:
        if not os.path.isfile(path):
            raise ValueError(f"no state file at {path}")
        rows = load(path)
        red, ready, ran, agree = checked(path, rows, ledger, window)
    except (OSError, ValueError) as exc:
        print("ERROR", exc)
        return 2
    red = [*more, *red]
    for name, why in red:
        print("RED ", name, "—", why)
    for name in ready:
        print("READY", name, "— its check passes now: look at it, then close it")
    blind = sum(r["kind"] == "fact" and not r["check"] and not r["closed"] for r in rows)
    note = f" · {blind} fact(s) nobody can rerun" if blind else ""
    seen = f"{ran} check(s) ran, {agree} row(s) compared with their source"
    print((f"RED {len(red)} problem(s): {seen}" if red else f"ALL GREEN {seen}" if ran else f"NOTHING RAN: {agree} row(s) still say what their source says, but no check ran, so none is shown to be true" if agree
           else "NOTHING CHECKED: no row has a source or a check, so this says nothing about the state") + note)
    return int(bool(red) or not ran + agree)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    for name, extra in {"add": ["kind", "text"], "amend": ["id", "text"], "close": ["id"], "show": ["id"], "sync": ["page"], "check": []}.items():
        p = sub.add_parser(name)
        for x in ["state", *extra]:
            p.add_argument(x, **({"choices": list(KINDS)} if x == "kind" else {"nargs": "?"} if name == "show" and x == "id" else {}))
        for flag, need, where in (("--window", True, ("add", "amend", "close")), ("--because", True, ("amend", "close")), ("--source", False, ("add", "amend", "close")), ("--check", False, ("add", "amend")), ("--ledger", False, ("check",))):
            if name in where:
                p.add_argument(flag, required=need, default=None if need else "")
    a = ap.parse_args()
    try:
        if a.mode not in ("add", "check") and not os.path.isfile(a.state):
            raise ValueError(f"no state file at {a.state}")
        if a.mode in ("add", "amend", "close"):
            if a.mode != "close" and a.check:
                if TRIVIAL.fullmatch(a.check):
                    raise ValueError("that command says nothing about the row")
                kind = a.kind if a.mode == "add" else next((r["kind"] for r in load(a.state) if r["id"] == a.id), "")
                (_, code, last), = run_checks([("", a.check)], home(a.state))
                if code in (126, 127) or bool(code) != (kind == "open"):
                    raise ValueError(f"the check has to {'fail now and pass when the work is done' if kind == 'open' else 'pass now'}; it gave exit {code}: {last}")
            with locked(a.state):
                rows = load(a.state)
                if a.mode == "add":
                    print(add(rows, a.kind, a.text, a.window, a.check, a.source)["id"])
                elif a.mode == "close":
                    print("closed", close(rows, a.id, a.because, a.window, a.source, cwd=home(a.state))["id"])
                else:
                    old = next((r for r in rows if r["id"] == a.id and not r["closed"]), None)
                    if not old:
                        raise ValueError(f"{a.id}: no such open row")
                    new = add(rows, old["kind"], a.text, a.window, a.check or old["check"], a.source or old["source"])
                    close(rows, a.id, a.because, a.window, a.source, new["id"], home(a.state))
                    print(f"{a.id} is now {new['id']}")
                save(a.state, rows)
            if a.mode != "close" and begins(rows[-1]) != told(rows[-1]):
                print("later windows read:", begins(rows[-1]))
            return 0
        rows = load(a.state)
        if a.mode == "show":
            one = [r for r in rows if r["id"] == a.id or r["kind"] == a.id and not r["closed"]]
            if a.id and not one:
                raise ValueError(f"{a.id}: no such row")
            print("\n\n".join("\n".join(f"{k}: {v}" for k, v in r.items() if v) for r in one) if a.id else show(rows))
        elif a.mode == "sync":
            with open(a.page, encoding="utf-8") as fh:
                text = fh.read()
            new = sync(text, rows)
            if new != text:
                put(a.page, new)
            print("block refreshed" if new != text else "block already current")
        else:
            return report(a.state, a.ledger)
    except (OSError, ValueError) as exc:
        print("ERROR", exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
