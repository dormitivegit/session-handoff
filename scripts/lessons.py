#!/usr/bin/env python3
"""One error ledger for every window: rank what will come back, keep a relapse owed until something stronger guards it, show who finds errors first.

Ledger = UTF-8 TSV, one row per occurrence, header:
  class   window   found_by   what   when_do   surfaces   rung   landed   proof   check
  class     stable short name of the kind of error          window    session or window id, rows in time order
  found_by  self | check | reviewer | user (| climb)        what      the actual wrong action, from evidence
  when_do   the moment it applies -> what to do instead     surfaces  every place or form it can occur, separated by ;
  rung      text < list < tool < auto < default: text is a debt, the best takes the wrong step away
                                                            landed    absolute path that carries the fix now
  check     from tool upward: one shell command, exit 0 = the protection still stands, run in the ledger's directory. state.py check --ledger
            runs every one ever built: once a day, not at every opening. A later row takes none away
  proof     the same protection pointed at the original mistake: one command that must fail now, or nobody has seen the check work

  lessons.py add   LEDGER --class C --window W --found-by F --what .. --when-do .. --surfaces .. --rung text [--proof "OWED: why"]
                                           the error itself, at once. A relapse is always taken down, and stays owed until it climbs or
                                           says, best in the same line, why nothing can guard against it or why a repeat costs little
  lessons.py climb LEDGER --class C --window W --rung R --landed P --check CMD --proof CMD [--surfaces ..]
                                           what guards against it now. From tool upward both commands are run: one has to pass, the other
                                           to fail. Never below the highest step the class has reached and still stands on
  lessons.py retire LEDGER --class C --because REASON --window W      it leaves the ranking and the checks; a return has to climb
  lessons.py retire LEDGER --class C --check CMD --because REASON --window W      only this check, which no longer holds; the class stays
  lessons.py rank  LEDGER [-k 8]           classes most likely to recur, each with the advice from the most windows, for the next opening
  lessons.py check LEDGER --window ID      exit 1 if a row of that window breaks the ladder
Bounds: it reads what was recorded. It cannot see an error nobody wrote down, or judge whether a class was named well,
whether a new place is real, or whether a proof happened: an independent reader has to."""
import argparse
import collections
import csv
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state

COLS = ["class", "window", "found_by", "what", "when_do", "surfaces", "rung", "landed", "proof", "check"]
RUNGS = ["text", "list", "tool", "auto", "default"]
RETIRED, CLIMB = "retired", "climb"
FINDERS = ["self", "check", "reviewer", "user"]
HALF_LIFE = 10


def load(path):
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE))
        head = rows[0].keys() if rows else COLS
    if [c for c in COLS[:-1] if c not in head]:
        raise ValueError("ledger header must be: " + " ".join(COLS))
    return [{c: (r.get(c) or "").strip().casefold() if c == "class" else (r.get(c) or "").strip() for c in COLS} for r in rows]


def places(row):
    return {p.strip().lower() for p in re.split(r"[;；、,，]", row["surfaces"]) if p.strip()}


def live(rows):
    last = {r["class"]: r["rung"] for r in rows}
    return [r for r in rows if last[r["class"]] != RETIRED]


def height(same):
    since = max((n for n, r in enumerate(same) if r["rung"] == RETIRED), default=-1) + 1
    return max((RUNGS.index(r["rung"]) for r in same[since:] if r["rung"] in RUNGS and (RUNGS.index(r["rung"]) < RUNGS.index("tool") or r["check"])), default=0)


def usual(seen):
    last = {r["when_do"]: n for n, r in enumerate(seen) if r["rung"] != RETIRED}
    return max(last, key=lambda w: (len({r["window"] for r in seen if r["when_do"] == w}), last[w]))


def rank(rows, k=8, half_life=HALF_LIFE):
    rows = live(rows)
    order = list(dict.fromkeys(r["window"] for r in rows))
    score, seen, now = collections.Counter(), collections.defaultdict(list), {}
    for r in rows:
        now[r["class"]] = r
        if r["found_by"] != CLIMB:
            score[r["class"]] += 0.5 ** ((len(order) - 1 - order.index(r["window"])) / half_life)
            seen[r["class"]].append(r)
    return [(c, {**now[c], "when_do": usual(seen[c]), "rung": RUNGS[height([r for r in rows if r["class"] == c])]}, seen[c]) for c, _ in score.most_common(k)]


def owed(rows, r):
    same = [p for p in rows if p["class"] == r["class"] and p["rung"] in RUNGS]
    k = next(i for i, p in enumerate(same) if p is r)
    if not k or r["found_by"] == CLIMB:
        return ""
    top, covered = max(RUNGS.index(p["rung"]) for p in same[:k]), set().union(*(places(p) for p in same[:k]))
    for p in same[k:]:
        level = RUNGS.index(p["rung"])
        guarded = level < RUNGS.index("tool") or p["check"]
        if guarded and (level > top or level == top and level and places(p) - covered) or re.match(r"OWED: \S.{19,}", p["proof"]):
            return ""
    times = sum(p["found_by"] != CLIMB for p in same[:k + 1])
    return f"{r['class']}: came back (time {times}) and nothing stronger than {RUNGS[top]} guards against it. What let it through, and can that be taken away? Then climb; a check only where a repeat cannot be undone; else say why not with --proof 'OWED: …'"


def check(rows, window):
    bad = []
    for r in rows:
        if r["window"] != window:
            continue
        tag = f"{r['class']}: "
        if r["rung"] == RETIRED:
            continue
        if r["rung"] not in RUNGS or r["found_by"] not in (*FINDERS, CLIMB) or not r["what"] or not r["when_do"]:
            bad.append(tag + "needs what, when_do, rung in " + "/".join(RUNGS) + ", found_by in " + "/".join(FINDERS))
            continue
        level = RUNGS.index(r["rung"])
        if r["check"] and level < RUNGS.index("tool"):
            bad.append(tag + f"rung {r['rung']} takes no --check; why nothing can guard against it goes into --proof 'OWED: why'")
        if level and "# its check was retired in" not in r["proof"] and not (r["landed"].startswith("/") and os.path.isfile(r["landed"])):
            bad.append(tag + f"rung {r['rung']} but nothing at landed={r['landed'] or '(empty)'}")
        if level >= RUNGS.index("tool") and not r["proof"]:
            bad.append(tag + "a check never seen to fail proves nothing: break it on purpose with the original mistake and two variants")
        if why := owed(rows, r):
            bad.append(why)
    return bad


def checks(rows):
    out = {}
    for r in live(rows):
        if r["rung"] == RETIRED:
            out.pop(r["class"], None)
        elif r["check"]:
            out.setdefault(r["class"], {})[r["check"]] = True
    return [(", ".join(c for c, cmds in out.items() if cmd in cmds), cmd) for cmd in dict.fromkeys(cmd for cmds in out.values() for cmd in cmds)]


def write(path, lines, row):
    old = [l + "\t" * (len(COLS) - 1 - l.count("\t")) for l in lines[1:]]
    state.put(path, "\n".join(["\t".join(COLS), *old, "\t".join(row[c] for c in COLS)]) + "\n")


def lines_of(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return fh.read().splitlines()


def add(path, row, climb=False):
    row = {c: state.line(row.get(c) or "") if c in ("check", "proof") else state.clean(row.get(c) or "") for c in COLS}
    row["class"], bad = row["class"].casefold(), []
    if not row["class"]:
        bad.append("needs a class")
    rung = row["rung"] or next((r["rung"] for r in reversed(load(path) if climb and os.path.exists(path) else []) if r["class"] == row["class"]), "")
    if row["rung"] in RUNGS[2:] or row["check"] and rung in RUNGS[2:]:
        for name, want in (("check", "pass now"), ("proof", "fail on the original mistake")):
            cmd = row[name]
            if not cmd or state.TRIVIAL.fullmatch(cmd):
                bad.append(f"rung {row['rung']} needs --{name}: a command that has to {want}, and could do otherwise")
                continue
            (_, code, last), = state.run_checks([("", cmd)], state.home(path))
            if code in (126, 127) or (code == 0) != (name == "check"):
                bad.append(f"--{name} has to {want}, but it gave exit {code}: {last}")
        if re.search(r"\.(?:md|txt)$", row["landed"]):
            bad.append(f"rung {row['rung']} landed in a text file: a text is rung text or list")
        if row["check"] and row["check"] == row["proof"]:
            bad.append("--check and --proof are the same command")
    with state.locked(path):
        rows = load(path) if os.path.exists(path) else []
        if climb:
            same = [r for r in live(rows) if r["class"] == row["class"]]
            if not same:
                return [f"no class {row['class']} in force: record the error first"], ""
            last, top = same[-1], height(same)
            row = {**row, "found_by": CLIMB, **{c: row[c] or last[c] for c in ("what", "when_do", "surfaces", "rung")}}
            row["landed"] = row["landed"] or (last["landed"] if row["rung"] == last["rung"] else "")
            up = RUNGS.index(row["rung"]) - top if row["rung"] in RUNGS else -1
            if (up < 0 or not up and not (row["rung"] != "text" and places(row) - places(last))) and not re.match(r"OWED: \S.{19,}", row["proof"]):
                bad.append(f"that is no climb, this class stands on {RUNGS[top]}: a higher rung, from list upward a new place, or --proof 'OWED: why nothing can guard against it'")
        debt = "" if climb else owed([*rows, row], row)
        bad += [b for b in check([*rows, row], row["window"]) if b != debt and b not in check(rows, row["window"])]
        if not bad:
            write(path, lines_of(path), row)
    return bad, debt


def retire_check(path, name, cmd, because, window):
    cmd = state.line(cmd)
    (_, code, _), = state.run_checks([("", cmd)], state.home(path))
    if not because.strip() or not code:
        return ["retiring needs a reason" if code else "this check still holds: nothing to retire"]
    with state.locked(path):
        lines, hit = [l for l in lines_of(path) if l.strip()], 0
        for n, l in enumerate(lines[1:], 1):
            cells = l.split("\t")
            if len(cells) == len(COLS) and cells[0].strip().casefold() == name.casefold() and cells[9].strip() == cmd:
                cells[8], cells[9], hit = f"{cells[8]}  # its check was retired in {window}: {state.clean(because)}".strip(), "", hit + 1
                lines[n] = "\t".join(cells)
        if hit:
            state.put(path, "\n".join(lines) + "\n")
    return [] if hit else [f"class {name} has no such check"]


def retire(path, name, because, window):
    with state.locked(path):
        rows = load(path)
        if not any(r["class"] == name.casefold() for r in live(rows)) or not because.strip():
            return [f"no class {name} in force" if because.strip() else "retiring needs a reason: what guards against it now, or why it cannot come back"]
        write(path, lines_of(path), {**dict.fromkeys(COLS, ""), "class": name.casefold(), "window": window, "found_by": "self", "what": " ".join(because.split()), "when_do": "-", "rung": RETIRED})
    return []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", nargs="?", choices=["add", "climb", "retire", "rank", "check"])
    ap.add_argument("ledger", nargs="?")
    ap.add_argument("-k", type=int, default=8)
    ap.add_argument("--window")
    ap.add_argument("--because", default="")
    for c in COLS:
        if c != "window":
            ap.add_argument("--" + c.replace("_", "-"), dest="col_" + c, default="")
    a = ap.parse_args()
    if not a.mode or not a.ledger or (a.mode in ("add", "climb", "retire", "check") and not a.window):
        ap.print_usage()
        return 2
    if a.mode in ("add", "climb", "retire"):
        try:
            bad, debt = (retire_check(a.ledger, a.col_class, a.col_check, a.because, a.window) if a.col_check else retire(a.ledger, a.col_class, a.because, a.window), "") if a.mode == "retire" else add(a.ledger, {**{c: getattr(a, "col_" + c, "") for c in COLS}, "window": a.window}, a.mode == "climb")
        except (OSError, ValueError) as exc:
            print("ERROR", exc)
            return 2
        done = {"retire": f"retired {'one check of ' if a.col_check else ''}{a.col_class}", "climb": f"{a.col_class} is now {a.col_rung or 'owed'}"}.get(a.mode, "added. Use the replacement the next time this comes up in this window: " + a.col_when_do)
        print("\n".join("REFUSED " + b for b in bad) or done + (f"\nOWED {debt}" if debt else ""))
        return bool(bad)
    try:
        rows = load(a.ledger)
    except (OSError, ValueError) as exc:
        print("ERROR", type(exc).__name__, exc)
        return 2
    if a.mode == "rank":
        for n, (c, now, seen) in enumerate(rank(rows, a.k), 1):
            print(f"{n}. {c} · {len(seen)} times in {len({r['window'] for r in seen})} windows · now {now['rung']} · {now['when_do']}")
    else:
        if not any(r["window"] == a.window for r in rows):
            print(f"window {a.window}: no row. Say so in the handoff only if nothing was corrected, disproved or failed a check.")
        bad = check(rows, a.window)
        print("\n".join(["OWED " + b for b in bad] or [f"window {a.window}: ladder holds"]))
        return bool(bad)
    return 0


if __name__ == "__main__":
    sys.exit(main())
