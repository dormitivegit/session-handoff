# Changelog

Versions follow `CARRIER_VERSION`. Earlier versions were developed in a private working copy; this repository
begins at 2.4.24. Every release here has passed the acceptance run of its time; `README.md` describes the current one.

## 3.0.21 — 2026-12-29

Two faults of 3.0.19, seen on the first real page that was written with it.

- **`receive.py` handed on mistakes that had been taken back.** A lesson that the last session had retired, and the line
  that retired it, still stood in the list of what went wrong. The next session could have followed advice that was known
  to be wrong. Retired lessons are left out now, as they already were in the ranking and in the checks.
- **`FROM_THE_USER` asks for one thing more:** what the user said that points the way the work should go, even as a
  passing thought. It had asked only for what was decided, corrected or forbidden, and such a thought was lost.

## 3.0.19 — 2026-12-29

Covers 3.0.16 through 3.0.19; none of these was published before. State files, ledgers and pages of 3.0.15 are read as
they are. To come from version 2, see README.

- **Why.** Pages grew with every session (also reported in #1), closing a session took too long, and an outside review
  found faults that the tests had missed. The page is now written for the model that takes over, not as a report.
- **Shorter pages.** An older row is shown with its first sentence, without the quotation it begins with; limits and
  settled routes stay whole. The command of a check is run, not copied. Five real pages, rendered again at 3.0.17, came
  out 18 to 28 per cent shorter.
- **No answer for every time the user spoke.** The draft prints those words once, and one slot, `FROM_THE_USER`, names the
  rows that hold what was decided, corrected or forbidden. There were 18 answers a page in the middle, and up to 72. In a
  rehearsal on an invented project, two sessions wrote the old way and three the new way; all five carried over
  the eight things that mattered. That shows no loss; it does not prove that there is none.
- **`receive.py`** goes by the time and number of the user's last words (`SAID_UNTIL`), so a page can be moved. It shows
  what went wrong in the session before, and says when the finish line is crossed already.
- **One reader at the end, not two helpers.** In 10 sessions with both, closing took 37 minutes in the middle; in 74 with
  the reader alone, 6. The sessions that followed were corrected about equally often. The helper who runs the work comes
  in when a costly result is made, not at the end.
- **Unfinished work may be put right in place.** Honest progress on an open row used to be reported as tampering: 10 of 13
  alarms on the largest real state file were false. The check of a row, and every other kind of row, may still not be
  edited by hand.
- **`lessons.py`** no longer lets a mistake climb down to a weaker guard, and shows the highest step that still stands. The
  reason why nothing can guard against it goes into the same line as the mistake.
- **`SKILL.md`** is a third shorter and carries the commands themselves, so that they need not be looked up.
- **Removed:** the import of version 2 pages (3.0.15 still does it).
- **Not shown:** whether the next session works better with this version.

## 3.0.15 — 2026-12-27

Covers 3.0.0 through 3.0.15; none of these was published before. A new design, not an update: a page from version 2 can
still be drafted from, see README.

- **Why.** Version 2 copied settled routes, open work, methods and the user's requirements from page to page and compared
  each page with the one before. Pages and rules kept growing, and a new session had to open many old pages to see a list
  whole. What accumulates now lives in one place and is shown, not copied.
- **The next session's first command**, `scripts/receive.py`: what the user said that the page does not have, then what
  no longer holds.
- **One state file per line of work**, `scripts/state.py`: rows can carry a source whose words are compared, and a check
  that is run. **One error ledger**, `scripts/lessons.py`: a mistake that comes back stays owed until something stronger
  guards against it.
- **`scripts/draft.py`** fills in what a program can know. It finds the record of the running Claude Code session by
  itself, so that every time the user spoke is on the page. `scripts/record.py` looks into such a record.
- **A short first page.** The two helpers come into play from the second page on.
- **The lint is new:** few findings, each for a harm that happened. It runs `DONE_WHEN`, which has to fail before the work
  is done, compares quotes with the session record, and refuses rows that were deleted or edited in place.
- **What the user says** is kept as a rule concrete enough to verify. Exact words stay for authorizations, money, red
  lines and refusals.
- **An example page**, made by the tools on an invented project and made again for every release.
- **Shorter.** `SKILL.md` went from about 21 KB to about 9 KB; how to call the scripts is in their `--help`.
- **Removed:** `references/`, the fill-in outline, the readout and its detectors, the version ledger and its checker, the
  receiver receipt, the old fixtures.
- **Not shown:** whether the next session works better with this version.

## 2.12.0 — 2026-12-14

- Settled routes carry forward. New lint rule `do-not-reopen-carry` (WARN) compares one edge, predecessor → this
  handoff: every predecessor `DO_NOT_REOPEN_UNLESS_TRIGGERED` item must be kept, covered by a pointer to the
  predecessor's whole list, or retired under `SUPERSEDED_OR_CORRECTED` / `AUTHORITY_OR_STATE_CHANGED` with the
  reason; anything else is named in the warning. Notes in parentheses may change; the item itself may not.
- SKILL.md states the rule in one sentence, and `tests/run_tests.py` now fails if that sentence disappears.
- Why: on a private corpus of 78 consecutive handoff pairs, 59% of settled items vanished silently between windows,
  and a broken "all predecessor items" pointer dropped a whole chain twice.
- Items are split only outside parentheses (real notes contain separators). Controls: a carried copy of each of the
  78 real lists raises nothing, removing one item raises exactly that item; two new fixtures, two discrimination
  probes, six mutants of the rule all caught.

## 2.11.4 — 2026-12-14

- `READOUT_COST` gains `attr_share` / `attr_tok`: the output share of messages that act on the handoff itself
  (loading this skill, touching the written handoff, lint, readout, cold read, archive, and staging files those
  commands consume), counted from the segment start to the end of the window. Only action fields are read
  (`file_path`, `command`, the cold-read prompt), never written content.
- `tok_share` is unchanged byte for byte. It spans everything between the first and the last handoff action, so task
  work done in between inflates it; it had been quoted downstream as "the cost of writing a handoff". Quote
  `attr_share` for that. On a private corpus of 63 recent handoffs, `tok_share` pooled 0.190 and `attr_share` 0.123.
- `tests/run_tests.py`: one new control of nine messages (interleaved task work, the handoff name quoted inside
  written content, a staged template, an upper-case cold-read description, archive steps after the segment end);
  five mutants of the new logic are all caught. The return annotation of `real_file_regression` now matches its
  three-value return.

## 2.11.3 — 2026-12-13

Covers 2.7.0 through 2.11.3 (developed in the private working copy; summarised here).

- SKILL.md rewritten from about 42 KB to about 21 KB. Rules kept, explanations moved out; the copyable receiver
  opening now lives in SKILL.md and the outline points to it.
- Two contract sentences that a compression pass dropped are back in SKILL.md: evidence sits with each load-bearing
  claim (a separate evidence section alone does not satisfy this), and a handoff without the authority record
  (adjudicated / authorized / not authorized / rejected) is not ready for a receiver. `tests/run_tests.py` now fails if
  either sentence disappears, and fails again if the guarded list shrinks against git HEAD.
- User requirements travel verbatim in `USER_REQUIREMENTS_VERBATIM=`, or as `USER_REQUIREMENTS_CANONICAL=<path>
  sha256=<hex>` plus this window's new lines. New lint rule `requirements-carry` compares one edge (predecessor →
  this handoff):
  - quote missing → WARN; quote kept but its source or note changed → separate WARN (an interpretation was merged into
    the record line);
  - when the canonical file was updated in place, the predecessor's pinned revision is recovered from git history by
    sha256 before comparing; if it cannot be recovered the comparison is reported as unverified;
  - format problems (a line it cannot read, a quote with no per-line source) are a HINT with line numbers, not a WARN;
    a quote without a source is still compared;
  - accepted forms: record IDs before the quote, `@` directly before the source, the source on the next line starting
    with `——`, labelled separator lines, whole-line notes, one note after the block field.
- Method entries no longer need a 新增 / 继承 prefix to be read. Carrier resolution takes the first spelling in the
  entry that resolves, then an absolute spelling elsewhere in the same file, before reporting a carrier as missing.
- Corrections captured in a window are sorted: line-level ones stay in the handoff; ones about how to work with this
  user on any workstream are also listed as `⇒ NOT_LANDED=待进跨线载体（用户定）` for the user to place.
- Receiver receipt reduced to four fields (`HANDOFF_ID`, `RECEIVER_SESSION_OR_ROLE`, `SOT_CONFLICT`,
  `OBSERVED_FAILURE_OR_GAIN`); the five yes/no fields were retired after a long run of receipts showed one value
  94–98% of the time. Those outcomes are read from the receiving session's own record instead.
- New lint rule `expectation-reading`: an expected value in a verification block needs an observed n/N reading.
- Diagnostics never echo a matched secret (now also JWT, bearer tokens, webhook URLs); category and location only.
- Readout: a file counts as read only when its body is visible in a tool result recorded after the opening; ties,
  missing or inverted timestamps leave it unverified.
- `--brief` lint output for routine self-checks (about 92% shorter on the fixture set).

## 2.6.1 — 2026-11-13

- Readout fixes from an independent review of 2.6.0 (all four blocking findings reproduced before fixing):
  - The working-directory lesson is now counted from what the host recorded (`environment` records whose new working
    directory is neither the start directory nor a temp directory), not by parsing command text; a transcript without
    such records reports the pattern as untested.
  - The pasted block may sit inside a fence that starts between `PROGRESS_AXIS=` and the first `READOUT_` line;
    recomputing still gives the same size line.
  - `READOUT_E3` drops the summed rate (different denominators were being added) and only counts a lesson as
    "zero for five windows" when those windows gave at least 20 opportunities; the rest are reported as untested.
- The snapshot line carries `tool=` (sha12 of the readout and of the pattern table), so two readings can be checked to
  come from the same instrument.
- The exit-status pattern only counts a read of `$?` after a pipeline whose last stage is a filter (`tail`, `head`,
  `grep`, …); renamed `pipe_filter_swallowed`.
- A failed validity check no longer calls the detectors (no traceback); `--session auto` breaks timestamp ties by the
  longer transcript.
- New lint rule `readout_block_rule`: warns when the pasted `READOUT_SIZE` text hash no longer matches the file (the
  handoff was edited after the readout ran).
- `references/readout.md`: what each readout line means and how a lesson pattern is registered. SKILL.md now gives
  `--session <path>` as the default command; `--session auto` needs `HANDOFF_TRANSCRIPT_ROOT`.

## 2.6.0 — 2026-11-12

- New `scripts/handoff_readout.py`: the handoff's progress axis is computed from the window's own transcript and
  pasted verbatim, instead of being written by hand. Output is ≤ 10 lines, starts with an input snapshot (path, line
  count, sha256, last timestamp) and ends with the exact recompute command; reruns are byte-identical.
- Lesson patterns (`scripts/lesson_patterns.py` · `scripts/lesson_detectors.py`) with canaries and a pinned detector
  hash; any mismatch makes the readout print "failed validity check" instead of numbers. A plain install ships an empty
  pattern table and says so.

## 2.5.2 — 2026-11-12

- Fix: the method-increment landing rule reported its registry cross-check as RUN whenever the registry variable was
  set, even if the file was never opened. It now reports RUN only after the registry is read and parsed, and NOT_RUN
  with the reason (and a warning) otherwise. Six-cell negative-control test.

## 2.5.1 — 2026-11-06

- Restored one load-bearing principle dropped in 2.5.0's de-duplication (a handoff must be usable without the producer's
  skill, hidden memory, or private reasoning), and a pointer for iteration windows to read receipts as a set first.

## 2.5.0 — 2026-11-06

- SKILL.md cut by about a third: version-axis and claim-ledger notes moved to `VERSION_LEDGER.md` (now part of the
  contract face), workflow first, repeated principles removed.
- The opening prompt only activates the first authorized action and points at the single `CLEARED_FIRST_ACTION`;
  it no longer copies the plan.

## 2.4.31 — 2026-10-25

- Step 12 becomes a write-time cold read: a context-free reader checks the handoff (`assets/cold-read-probe.md`) and the
  result is recorded as `COLD_READ=`; new lint rule `cold_read_rule` warns when the record is missing.
- Tests now also run every fixture through lint's text mode, so a crash outside `--json` fails the suite.

## 2.4.30 — 2026-10-18

- Evolution-kernel rule follows real writing: heading forms, entries inside fences, and inherited ranges ("K1 to K5,
  as before") are recognized; an empty kernel section warns. Entry numbers of any width are parsed (three-digit ids no
  longer drop out).

## 2.4.29 — 2026-09-23

- The placeholder rule no longer treats text inside HTML comments (single-line or multi-line) as unfilled slots:
  comments are not rendered, so an angle bracket there is not a value. New discrimination-matrix row.

## 2.4.28 — 2026-09-23

- Skill description now names the problem it solves and the terms people search for (session / context handoff), so
  agents and search can find it; the trigger sentence is unchanged.
- README states the problem, what you get, a quick start, an example, when to use it, and how it compares.

## 2.4.27 — 2026-09-22

- Standing rulings in a method increment must carry a verbatim-source anchor (`<transcript> @ <timestamp>`), so the
  next session can read the original words instead of a paraphrase. Checked by the method-increment landing rule for
  handoffs dated on or after the rule's floor; new fixture and discrimination-matrix row.
- Guidance: turn a recurring error into a class-level check — one definition, a registry tested across all forms, a
  structural guard, and a control that must flip — rather than an instance patch.
- Contract wording: a handoff is a capability-elevating transfer, not a high-fidelity copy.
- Volatile readings: write the command that produces a pass count, not the count. The contract records why no rule
  flags a bare fraction: it cannot be told apart from a sealed historical citation.

## 2.4.26 — 2026-09-22

- Neutral wording in judge messages and self-test strings.

## 2.4.25 — 2026-09-22

- Discrimination-matrix anchors must be unique in comment-stripped source; this is checked while iterating, not only
  when building.

## 2.4.24 — 2026-09-22

- Location-independent self-references (`$SKILL_ROOT/…`), with one path grammar and one resolver for every path the
  lint and the tests read; new path-grammar face.
- Sealed test environment; new hermetic face.
- Frozen-face rename register, so a renamed fixture is not mistaken for a removed one.
