# session-handoff

[![tests](https://github.com/dormitivegit/session-handoff/actions/workflows/tests.yml/badge.svg)](https://github.com/dormitivegit/session-handoff/actions/workflows/tests.yml)

A skill for **Claude Code** users whose work is longer than one session.

You write a handoff, then you say one more thing, and the next session never hears of it. Or the handoff says "done",
and by the next morning that is no longer true. With this skill the next session starts with one command, and this is the
first thing it sees:

<!-- what the next session sees -->
```text
AFTER THIS PAGE WAS WRITTEN THE USER SAID 1 THING(S). They count more than the page:
── 2026-03-16T12:41:00
One more thing: she needs the delivery country as well.
WHAT WENT WRONG IN THE WINDOW BEFORE, 1. Where the same comes up, do the other thing:
- the export of the 14th was called done with three orders missing ⇒ before calling an export done -> sh count_orders.sh DAY

RED  F1 the export of the 14th is complete — exit 1: shop 212, export 213
RED 1 problem(s): 2 check(s) ran, 3 row(s) compared with their source
```

- **What you said last comes first.** The command reads the old session's record and shows everything you said after the
  handoff was drafted.
- **What went wrong last time stands beside it**, each with what to do instead.
- **"Done" and "decided" are checked again, not believed.** A finished thing can carry a command, a decision carries the
  file that says so. What no longer holds is red.

## Install

```bash
git clone https://github.com/dormitivegit/session-handoff ~/.claude/skills/session-handoff
```

Claude Code picks it up at once, also in a session that is already open. If `/session-handoff` is not there, type
`/reload-skills`. To update, run `git pull` in that folder; to remove it, delete the folder.

It runs on macOS and Linux and needs git, bash and Python 3.9 or newer, nothing else. **It does not start on Windows
yet**: `scripts/state.py` uses file locks and process groups that Windows does not have
([#1](https://github.com/dormitivegit/session-handoff/issues/1)). The tools run commands that stand in your handoff
files: [SECURITY.md](SECURITY.md) says which.

## Your first page

At the end of a session, type:

```text
/session-handoff
```

You get **one page**, `HANDOFF_*.md`: what the work has to reach, where it stands, the first step and a command that shows
when it is finished, why things are the way they are, and which rows hold what you decided. It is written for the next
session, not for you. [Here is a filled-in one](examples/HANDOFF_order-export.md), from an invented project.

The page ends with a block of text. Paste that into a new session, and it takes over from there.

The first page is the short way. Two of its lines say `NOT YET: first page`, because nobody but its writer has looked at
it, and the lint goes on warning about that.

## When you use it again

These come into play from the second page on. Claude Code keeps them up; you can read them, but need not.

| | |
|---|---|
| **The state file**, one per line of work | What you want, limits, facts, unfinished work, settled routes, ways of working. A row can name its source, whose words are compared, and a check, which is run. Rows are closed with a reason and never deleted, so nothing has to be copied from page to page. Limits and settled routes are shown whole, other older rows by their first sentence, which keeps that list short; what is written by hand on a page can still grow |
| **The error ledger**, one for everything | Each mistake, what to do instead, and what guards against it now: text → list → tool → auto → default. A mistake that comes back stays owed until something stronger guards against it, or a reason says why nothing can |
| **One reader**, one round | A helper who knows nothing reads the page before it is handed over. A second helper runs the work itself, only when a mistake in it would be costly and nobody but its maker has run it |

## By hand

Everything is a small program with a `--help`. In an empty directory:

<!-- quick start -->
```bash
S=~/.claude/skills/session-handoff/scripts
python3 "$S/draft.py" --first --state LINE_STATE_billing.tsv --ledger LESSONS.tsv --out HANDOFF_billing.md
python3 "$S/lint_handoff.py" HANDOFF_billing.md
python3 "$S/receive.py" HANDOFF_billing.md
```

`draft.py` fills in what a program can know and leaves the rest open. `lint_handoff.py` refuses the page while a slot is
open. `receive.py` is the command the next session starts with; it also says when the finish line is crossed already.

```text
SKILL.md                             what Claude Code follows
assets/cold-read-probe.md            what the reader who knows nothing is asked
examples/HANDOFF_order-export.md     a filled-in page, invented, made by the tools themselves
scripts/draft.py                     drafts a page
scripts/lint_handoff.py              refuses a page that would hurt its receiver
scripts/receive.py                   the first command of the next session
scripts/state.py                     the state file
scripts/lessons.py                   the error ledger
scripts/record.py                    looks into a session record: said, around, find
tests/run_tests.py                   the whole suite; --quick for the short one
```

The session record is the file Claude Code keeps under `~/.claude/projects`. It is found by itself; `--session FILE` or
`HANDOFF_SESSION_RECORD` names another. Records of other tools are refused, never reported as empty. The opening of a
page starts with `/goal`, which keeps a session going until its finish line is met.

**Coming from 3.0.15:** nothing to do. Its pages, state files and ledgers are read as they are.

**Coming from version 2:** version 3 is a new design. 3.0.15 is the last version that reads the old pages. Go back to it
for one draft from your last page, which fills a new state file, and then go on with the current version:

```bash
cd ~/.claude/skills/session-handoff && git checkout ec6b638
python3 scripts/draft.py --predecessor OLD.md --state LINE_STATE_x.tsv --ledger LESSONS.tsv --out NEW.md    # with your own paths
git checkout main
```

## What is known, and what is not

- **There is no controlled comparison: nobody has shown that the next session works better with this than without.**
- Its author uses it, with Claude Code. One other user has reported on it: two weeks with version 2, on Windows, in
  another tool ([#1](https://github.com/dormitivegit/session-handoff/issues/1)).
- In December 2026 the code of 56 repositories, handoff and memory tools among them, was searched, not run. None was
  found that shows what the user said after the handoff was written. The nearest, memhole, lists the last prompts of the
  previous session. Checking again is not new: Agentcheckpoint, for one, reruns recorded test commands. None was found
  that also compares decisions with their source.
- The tests run whole journeys on an invented line of work, then switch off 139 protections one at a time; each time a
  test has to turn red.
- It cannot tell whether a check is a good one, or whether what a page says is true. It sees neither mistakes nobody
  wrote down nor files written by commands.

Apache-2.0. Changes: [CHANGELOG.md](CHANGELOG.md).
