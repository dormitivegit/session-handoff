# Progress-axis readout (`scripts/handoff_readout.py`)

Read this when you paste the readout into a handoff for the first time, when a line in the block surprises you, or
when you register a new lesson pattern. You do not need it for routine handoffs.

## Running it

```text
python3 $SKILL_ROOT/scripts/handoff_readout.py --session <this window's transcript .jsonl> --handoff <this handoff's absolute path>
```

- Run it **after the last edit** to the handoff, then paste the output verbatim under one line
  `PROGRESS_AXIS=handoff_readout output (verbatim)`. Fences around or inside the pasted block are fine.
- `--session auto` searches transcript roots for the session that wrote the handoff. A plain install has no roots
  configured, so pass `--session <path>` or set `HANDOFF_TRANSCRIPT_ROOT` (one or more directories, `os.pathsep`-separated,
  each holding `*/*.jsonl`). Without either, `auto` exits 2 with an explicit message — it never guesses.
- Only the transcript format the script parses is supported (one JSON record per line: assistant `tool_use`, user, and
  `attachment` records); a transcript without such records prints `UNSUPPORTED` on the snapshot line. A transcript in
  another host's record format (`session_meta` / `response_item` records) prints `UNSUPPORTED_HOST(rollout)` and only a
  `READOUT_RECOMPUTE` line — no pattern zeros. A supported transcript with no main-line tool call in range prints
  `NOT_MEASURED` on the pattern and E3 lines.
- `--prior` takes `path:n` pairs (comma-separated) and is normally omitted: the script then pins the previous five windows itself;
  a malformed value exits 2 with one error line before any reading.
- Command detectors also read inside `$(…)` and backticks (not inside single quotes; `$((…))` is arithmetic).
- User input = `user` text records **and** `attachment.queued_command` prompts (messages typed while a turn is running).
- The last line, `READOUT_RECOMPUTE`, is the exact command a third party runs to get byte-identical output.

## What each line means

| Line | Meaning | Use |
|---|---|---|
| `READOUT_SNAPSHOT` | transcript path, line count `n`, sha256 of those `n` lines, last timestamp inside them, `tool=` sha12 of the readout and of the pattern table | proves which input and which instrument produced the block |
| `READOUT_PATTERNS` (two lines) | per registered lesson: violations / opportunities in this window, and the same summed over the previous five windows | a lesson that goes from 0 to >0 is the one the next window should restate |
| `READOUT_E3` | `E3b` = lessons with zero violations in this and the previous four windows **and** at least 20 opportunities over those five; lessons below that floor are counted as `未测` (untested), not as zero | never read as "mechanism in place" |
| `READOUT_RECEIVE` | touch and confirmed text of the specified handoff in the first three tool calls after the opening. `unverified=1@k` identifies a touch with insufficient evidence for a positive body reading | guardrail |
| `READOUT_HUMAN` | whether the user asked for a window switch; how many user messages restated something already said | report only |
| `READOUT_COST` | `tok_share`: output share from the first handoff action to the last mention of the handoff, lint or cold read — everything in between counts, so task work interleaved there inflates it (upper bound). `attr_share`: output share of messages that act on the handoff itself (load this skill · touch the written handoff · lint · readout · cold read · archive · staging files those commands consume), from the segment start to the end of the window | guardrail; quote `attr_share` as the cost of writing a handoff, never `tok_share` |
| `READOUT_SIZE` | characters of the handoff, its opening prompt and its evolution kernel (pasted block excluded); `text_sha` of that text | guardrail; `lint` warns when the pasted `text_sha` no longer matches the file |
| `READOUT_VERIFY` | where a handoff has verification blocks, the counts of confirmed, invalid and unverified runs. A confirmed row gives its block line, result record, cwd/command fingerprint and count | compare the actual result with the stated expectation |

If the pattern table fails its validity check (detector sha or canary mismatch) the two pattern lines and the E3 line
say `未过效度门` and print no numbers. An install whose table is empty says `无登记模式`; every other line still prints.

Give the opening the exact path. Quote paths with spaces. A relative read is confirmed only against the recorded working
directory of that call. The opening and tool order come from snapshot record order. `Read` needs a result that identifies
the returned file and contains its text. Bash needs an explicit supported system reader such
as `/bin/cat` and stdout attributed to it. In both cases the body must appear in the model-visible tool result.
Unqualified readers, shell status messages and ambiguous compounds remain
unverified. For a positive body reading, both recorded timestamps need explicit time zones and the call must be strictly later than the opening. Tied, missing or inverted timestamps leave an otherwise visible body unverified. Offsets refer to the first three recorded calls. @0 means the first call. It does not mean elapsed time zero. A queue record is not proof of delivery. This measures visible text and recorded order, never understanding, compliance or causation.

Put each production verification command in its own Bash fenced sub-block and label the reported count, for example
`# Dependency graph (expect OK; actual 12/12)`. The lint checks the annotation. Run the readout against the handoff and the
authorized host transcript. To bind a run to its scope, place one `# VERIFY_SCOPE <JSON>` comment below the expectation.
Give it `id`, absolute `cwd`, absolute production `entry` and `entry_sha256`, absolute `input`, input `sha256` and
the expected `total`. The entry must be the invoked file or the script operand of a direct call through the
readout's absolute Python executable or `/usr/bin/python3`. For
multiple inputs, use the production check's manifest. The checker emits one `VERIFY_RESULT <JSON>` line on stdout with
the same fields except `cwd`, plus integer `n` and `status`. Compute both hashes from the entry and input used by
the check. Only `status: "PASS"`, a known successful tool result and the stated count can confirm the run.

The run must follow a successful whole-file Write of the current handoff body. Captured writes affecting the scoped
entry or input must precede the run and agree with its recorded digest. Overlapping writes and ambiguous relative
aliases leave the revision unverified.
Unattributable shell stages, plain ratios and
missing evidence remain unverified. Pin the transcript
before pasting the generated block, which is excluded from body identity. This checks the recorded run and declared scope.

## Lesson patterns (`scripts/lesson_patterns.py`, `scripts/lesson_detectors.py`)

A pattern turns one recurring lesson into a count. Two kinds of detector exist:

- **command detectors** `detect(cmd) -> (opportunities, violations)` read one main-line Bash command;
- **window detectors** `detect(window) -> (opportunities, violations)` read what the host recorded, not what the
  command said. The shipped one, `cwd_escape`, counts host `environment` records whose new working directory is neither
  the session's start directory nor under a temp root. A host that writes no `environment` records yields 0 opportunities
  (untested), not 0 violations.

Each row of `PATTERNS` carries: `id` (detector name) · `short` (label in the block) · `lesson` (the rule in words) ·
`opportunity` (the denominator) · `unit` · `canary` (≥3 expected-violation and ≥3 expected-clean cases; window
detectors take `{"start": dir, "moves": [dir, …]}`) · `pos_control` / `neg_control` (a real window with >0 and one with
0) · `self_reports` / `self_report_missed`. `DETECTOR_SHA` pins the detector file; the readout re-checks it and the
canaries on every run.

Registering or changing a pattern (the row and its detector are frozen during a measurement period; change = new id):

1. Write the detector and canaries; every canary must hold.
2. Run it over a frozen corpus of real transcripts: there must be a positive-control window (>0) and a
   negative-control window (0 with opportunities).
3. Self-report check: every handoff whose "what the writer got wrong" section names this lesson must show ≥1
   violation in the writing session. For a window detector a zero there is only excused when an independent
   witness shows the described action had no effect; otherwise it is a miss.
4. Any failure ⇒ the pattern does not ship. Record the gate output and pin the detector sha in the table.
