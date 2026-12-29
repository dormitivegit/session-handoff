---
name: session-handoff
description: Use when this session must hand its work to a fresh session, model, or agent: at a session boundary, before the context window or usage limit runs out, at a phase change, or when the user asks for a handoff (交接件 / 切窗 / 收窗 / 新窗继续). Leaves checks, state and one page that the next window starts from. Not for reading a received handoff or for standalone status-file decisions.
---

# Session Handoff

<!--
CONTRACT_VERSION = 3.0
CARRIER_VERSION = 3.0.21
-->

The next window uses the page, not the user. The full record of this window is on disk and can be searched (`record.py`), so write only what steers the next window's work and is not found there.

**Write one** when the work crosses to another session, or when the same spot has been corrected twice: a fresh start with a better first paragraph beats a third correction. **Write none** when the same work goes on (let the session compact), when the topic changes for good, or as an archive of a step. A handoff grants no permission and never runs the receiver's task.

`$S` is the folder `scripts` beside this file, `$W` the first eight characters of the name of this session's record.

```text
python3 $S/lessons.py add LEDGER --class NAME --window $W --found-by self|check|reviewer|user --what "the wrong action" --when-do "the moment -> what to do instead" --surfaces "place; place" --rung text [--proof "OWED: why"]
python3 $S/lessons.py climb LEDGER --class NAME --window $W --rung tool --landed /FILE --check "passes now" --proof "fails on the original mistake"
python3 $S/state.py add STATE want|limit|fact|open|settled|method "TEXT" --window $W [--source FILE] [--check "COMMAND"]
python3 $S/state.py amend STATE ID "TEXT" --because "WHY" --window $W
python3 $S/state.py close STATE ID --because "WHY" --window $W [--source FILE]
```

`want`, `limit` and `settled` need a `--source` that has their words: those in 「」, else those before " — ". The check of an `open` row fails now and passes when the work is done; any other passes now. The rest stands in `--help`.

## First, what this window learned

This is where the next window gets better, so it comes before the page.

- **Every fault in your own work** → `lessons.py add`: claimed before it was checked, done twice, stopped by a check, proved wrong by a helper or the user. The next window sees these when it opens. First take away what let the fault through; a new check only where a repeat cannot be undone, for a check teaches people to satisfy the check. When a class comes back, climb, or give the reason in the same line (`OWED:`). The same workaround in unrelated places means that the design is wrong: go up to that.
- **What changed on the line** → `state.py`. The first sentence says what to do and by when, for later windows see only that; then one reason. Figures and history stay in the file it cites. What the user said goes in as a rule concrete enough to verify (when, what, why, what shows that it was done), exact words only for an authorization, money, a red line, or a refusal with its "not". A decision is written first where the project keeps its decisions. Give a row a check wherever one command can prove it. Close what is finished, and a want whose rule by now stands in a file of rules that every window here loads by itself: with its words there and that file as `--source`.
- **A rule for working with this user on any line** → the host's cross-project memory.

## Then the page

1. `python3 $S/draft.py --predecessor OLD --out NEW`. A line's first page: `--first --state STATE --ledger LEDGER`.
2. It prints what the user said in this window. Pick out what decides, corrects or forbids something or points the way the work should go, even as a passing thought, see that each has its row, and name the rows in `FROM_THE_USER`; the rest is left in the record.
3. Fill the slots, each says what belongs there, in the language of the user's files.
4. **One reader, one round.** Give a helper without context only the page's path, with `assets/cold-read-probe.md`; repair its critical gaps once and stop, for a further reading finds as many again. When a finding shakes the approach, change the approach, not the details. Asking for a handoff is asking for this reader; only a refused spawn, quoted, excuses it.
   A second helper goes beside it only for a costly result that nobody else has run: hard to undo, money, runs with nobody watching, a number the user decides from. It gets the goal, the thing that runs, its result and the limits, nothing about where to look, and tries to prove it wrong by running it; a fault or two planted in a copy shows whether it really looked. Reproduce what matters before you act on it.
5. `python3 $S/state.py sync STATE PAGE`, run every script you changed, `python3 $S/lint_handoff.py PAGE`. Read how many rows were compared, not only the colour. Fix what it reports and commit the page with the state file and the ledger. Tell the user in a few lines: result, gain and cost, what is hardest to undo, what nobody else checked, what only the user can decide.

**First page, no error ledger anywhere yet:** no helper. Both files next to the page, one `want` row, `NOT YET: first page` in `VERIFIED` and `COLD_READ`. Lint goes on warning that nobody else has looked; tell the user so in one line.

## Gotchas

- **A filled field is not a true one.** An early version called a page clean in which every field read "blah". Finding nothing is not approval.
- **A page is out of date when it is finished.** In 26 of 35 windows more was said after it was written. The receiver's first command reads that from the record; if it changes the page while you still can, draft again instead of patching.
- **A count of what is missing may be a count of what the parser cannot read.** Look at a few of the originals first.
- **One-time permission is history, not a grant.** Permission, money, production, deletion and secrets are `limit` rows: the exact scope authorized, what is already executed, what is not authorized, what must be protected, who else is writing, what stops it. An unapproved next gate (`NEXT_GATE_AUTHORIZATION`) does not freeze a cleared first step (`RECEIVER_MODE`).
- **Never call history checked that you could not open, and never bring back a rejected route under a new name.**
