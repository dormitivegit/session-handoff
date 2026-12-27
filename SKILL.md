---
name: session-handoff
description: Use when this session must hand its work to a fresh session, model, or agent: at a session boundary, before the context window or usage limit runs out, at a phase change, or when the user asks for a handoff (交接件 / 切窗 / 收窗 / 新窗继续). Turns what this window learned into checks, state and one page the next window starts from, so it begins higher instead of re-reading the record, re-asking settled questions or repeating a corrected error. Not for reading a received handoff or for standalone status-file decisions.
---

# Session Handoff

<!--
CONTRACT_VERSION = 3.0
CARRIER_VERSION = 3.0.15
-->

The full record of this window is already on disk, and the next window can look into it (`scripts/record.py`). Copying it adds nothing. A handoff earns its place by giving what the record does not:

1. **Lessons as environment.** An error made here becomes a check, a tool or a default that the next window meets without remembering it.
2. **State that can be rerun.** "Done" comes with a command, "decided" with the file that says so. The next window runs one line (`receive.py`), sees what the user said after the page was written, and knows what still holds.
3. **Reasons.** Why the route changed, what was tried and dropped, what will look right and be wrong.
4. **A first step that can fail.** What to read, what to do, a command that turns from red to green, when to stop.

**Do not write one** when the same work simply goes on (let the session compact), when the topic changes for good, or as an archive of a step. Do write one when the work must cross to another session, or when the same spot has been corrected twice: a fresh start with a better first paragraph beats a third correction.

Write in the language the user's files are written in. Turn what the user says into a rule concrete enough to verify: when it applies, what to do, why, and what shows that it was done. Without the last it is still a wish. The user's exact words stay only where the scope hangs on them: an authorization, money, a red line, a refusal, and wherever `draft.py` puts or asks for them. A handoff grants no permission and never runs the receiver's task.

## What this window learned

The opening of the page already told this window to book errors when they happen. Before writing, book what is still missing. `$S` is the `scripts` directory next to this file; `lessons.py --help` and `state.py --help` say how, and what each rung and each kind of row means.

- **An error** goes into the ledger with `lessons.py add`; one that came back has to climb: text → list → tool → auto → default. When nothing can guard against it, `OWED: why` is honest, a reworded row is not. The same workaround in unrelated places means the design is wrong; go up to that. A step that is gone, or that the model no longer gets wrong: `retire`.
- **What changed on the line** goes into its state file: `state.py add`, `amend`, `close`. One file per line of work, never copied. `ID` is the first eight characters of the session record's name.
- **A decision has one home.** Write it where the project keeps its decisions, then add the row in the same words with that file as `--source`; your own note comes after ` — `. Quote a refusal with its "not".
- **Unfinished work carries its own finish line:** `--check` on an `open` row fails now and passes when the work is done.
- **A good check** is one command, needs no login or service, passes or fails without interpretation, gives the same answer twice, takes seconds, changes nothing. If it has never failed, you do not know that it checks anything.
- A rule about how to work with this user on any line goes into the host's cross-project memory, with the words and their source.

## Writing the page

**No error ledger anywhere yet? Then this is the user's first page, and it stays short:** steps 1 to 4 and 7, both files next to the page, one `want` row. Write `NOT YET: first page` into `VERIFIED` and `COLD_READ`. Lint goes on warning that nobody else has looked; tell the user so in one line. From the second page on, every step.

1. `python3 $S/draft.py --predecessor OLD --out NEW`. It fills in everything a machine can know and leaves judgement as open slots marked FILL, which lint refuses. A line's first page: `--first --state STATE --ledger LEDGER`. A predecessor from before the state file: name `--state` and `--ledger` too; the whole trail behind it is imported once.
2. **For every time the user spoke, one answer:** `decision` and the row or file that now holds it · `missing` and the class of this window's ledger row that supplies it, a context, a check, a tool, a default, so that it need not be said again · `nothing:` and why. This is where the window improves the next one, so do it before the prose.
3. Fill the kernel; each slot says what belongs there. A target you chose yourself is marked as yours. For an action on every instance, the first step is a search for the whole set.
4. Write **Why**: only what nobody would find in the files or the record within a minute. No narration, no inventory.
5. **Have the work run by someone who did not make it.** A fresh helper gets the user's goal, the thing that runs, its result and the limits, and nothing about where to look: a list of questions turns a reviewer into a pupil. Plant a fault or two in a copy to learn whether the helper really looked. The helper writes its own report; you reproduce what matters before acting on it, and confirmed findings become ledger rows with `found_by=reviewer`. Send step 6 out at the same time.
6. Give only the page's path to a reader without context, with `assets/cold-read-probe.md`. **One round each:** collect what both found, repair once with content, stop. Every further reader finds something more; that is no sign that the page is bad. When what they find shakes the approach, change the approach, not the details. Asking for a handoff is asking for these two helpers; only a refused spawn excuses them, quoted.
7. `python3 $S/state.py sync STATE PAGE`, run every script you changed, then `python3 $S/lint_handoff.py PAGE`. Fix what it reports, commit the page with the state file and the ledger, and tell the user in a few lines: result, what it gained, what it may cost, what only the user can decide.

## Gotchas

- **A filled field is not a true one.** An early version of this skill called a page clean in which every field read "blah". Whatever a machine can run or look up, it now does; the rest is why steps 5 and 6 exist. Finding nothing is not approval.
- **A page is out of date when it is finished.** In 26 of 35 windows the user said more after the handoff was written, up to eleven times. The receiver's first command reads that from the record. If the user says something that changes the page while you still can, draft again instead of patching.
- **A path alone is not read.** In six windows in a row nobody opened the file a handoff pointed to before starting work. That is why the page shows the state rows themselves.
- **A check teaches people to satisfy the check.** After a carry-over check went in, items copied whole fell from 45% to 19% while "see the predecessor" rose from 27% to 72%, and a reader had to open fifteen files.
- **Your own number can become the goal.** "Shorter", "fewer", "100% carried" are easy to measure and were each mistaken for what the user wanted.
- **What stays text is a debt, not a result.** Prefer a default that takes the wrong step away.
- **A count of what is missing may be a count of what the parser cannot read.** Look at a few of the originals first.
- **Shorthand is a wall.** "F4" or "R25" tells a fresh reader nothing. When you touch such a row, `state.py amend` it into plain words.
- **Green says nothing about what was not looked at.** Read how many rows were compared, not only the colour.

## Limits

Permissions, deletion, production, accounts, payment, secrets, security and irreversible work: `limit` rows with the exact scope authorized, what is already executed, what is not authorized, what must be protected or restored, who else is writing, and what stops it. One-time permission is history, not a grant. Two axes stay apart: what the receiver may do now (`RECEIVER_MODE`) and whether the next gate is approved (`NEXT_GATE_AUTHORIZATION`); an unapproved gate does not freeze a cleared read-only step. Never put a credential, private reasoning or unrelated work on the page, never invent a path, hash, date or result, never describe history you could not open as checked, and never bring back a rejected route under a new name.

What this skill does not do: it cannot tell whether a check is a good one, it sees neither errors nobody recorded nor files written by commands, and it can read what the user said only from the kind of session record `record.py` names. Whether it makes the next window better is read from the session records, how often the user had to correct and to speak; not from the ledger, which the windows write themselves.
