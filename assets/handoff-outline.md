# Adaptive Handoff Outline

Contract version 2.3. Use this as a content and receiver-readiness guide. It is **not** a mandatory fixed template. Rename, combine, reorder, or omit sections to fit the task. Never output empty sections.

# <Project / Workstream> — Session Handoff

## Continuity Kernel

For any handoff the receiver must continue, put this first. Field names may adapt; the semantics may not be dropped. Write `NONE` / `UNKNOWN` / `CONFLICT` rather than silently autofilling.

```text
WORKSTREAM_OR_PROJECT=
CURRENT_POSITION=
CURRENT_AUTHORITATIVE_STATE_OR_SOT=
CLEARED_FIRST_ACTION=
RECEIVER_MODE=
NEXT_GATE=
NEXT_GATE_AUTHORIZATION=
FINAL_AUTHORITY=
```

## Receiver Immediate Brief

Use the kernel once. Attach the first action's source, disconfirming check, done and stop branches there. Include task, role, cause of transition, constraints, current inputs and effects already observed. See §12 for activation.

## Delta from Predecessor (when a predecessor exists)

```text
PREDECESSOR_HANDOFF_ID=
NEW_SINCE_PREDECESSOR=
  - change and a reproducible source
AUTHORITY_OR_STATE_CHANGED=
SUPERSEDED_OR_CORRECTED=
UNCHANGED_CRITICAL_ANCHORS_CARRIED_BY_REFERENCE=
```

Provide a single .md path, using backticks for spaces. Keep receipts, seals and competing candidates out of this field. With no predecessor, omit this section or write `NOT_APPLICABLE`. Never emit an empty shell table, and never treat a similarly named document as lineage.

## Revalidation Boundary (long projects, or where repeat-verification risk exists)

```text
REVALIDATE_NOW=
CARRY_FORWARD_AS_ACCEPTED=
DO_NOT_REOPEN_UNLESS_TRIGGERED=
REOPEN_TRIGGERS=
```

This boundary must never block verification demanded by new evidence, an updated user ruling, or a current-SOT conflict.

## Window Altitude (candidate protocol, advisory)

For a dual-channel / multi-window handoff, fill at window closure; missing fields get a WARN, not a closure block — the protocol is a candidate (SKILL.md, advisory) (definitions verbatim from the window-altitude protocol):

```text
L_CARRY        本窗口收口时抵达的层级（L0–L3）
L2_MECHANISMS  本窗口已自主形成的 L2 机制清单（一行一条，可回锚）
NEXT_FLOOR     下一窗口的**起步下限**——新窗口不得在此级以下重新论证
```

Each `L2_MECHANISMS` entry line ends with a machine-resolvable anchor — `<path>#<markdown heading>` or `<path>:<line-number>`, path absolute, relative to this handoff file, or `$SKILL_ROOT/`-rooted (resolved to this skill's own directory, so the anchor survives relocation). A bare semantic event id (`E5`, `A6b`, `M1`) is not an anchor: no path, no machine resolution. Filled example:

```text
L_CARRY=L2
L2_MECHANISMS=
  - 检查器能抓到什么由它读什么决定 — $SKILL_ROOT/SKILL.md#Advisory lint
  - 交接面缺高度字段 ⇒ 重述成本被误当推进成本 — $SKILL_ROOT/references/handoff-method.md:1
NEXT_FLOOR=L2
```

At L_CARRY=NEXT_FLOOR=L3 the scale saturates. Use a discriminating measure there. Otherwise, cross-window progress: 进度 = L_CARRY(n+1) > L_CARRY(n)；相等 ⇒ 原地踏步，如实登记，不粉饰为「巩固」「夯实」；低于 NEXT_FLOOR 的产出除非推翻该级结论，否则记为**回退轮**。

The advisory lint warns — WARN tier only (re-adjudicate the ERROR tier when the protocol reaches its 3rd independent empirical and its §1 channel-count correction lands) — on missing fields in an altitude-scope handoff, out-of-set values, `NEXT_FLOOR` above `L_CARRY`, and `L_CARRY ≥ L2` without resolvable mechanism anchors.

## Landed Protocols Index

Distinct from `CURRENT_AUTHORITATIVE_STATE_OR_SOT` (current authoritative **state**): this carries what the system has **already built** — protocols, mechanisms, task roots — one line each with pointer + when-to-read. Bind it to a **mechanical enumeration source**; a recall-only list cannot list what the author does not know exists (named `LANDED_PROTOCOLS_INDEX` to avoid the asset-library `ASSET_INDEX` name collision):

```text
LANDED_PROTOCOLS_INDEX=
  [enumerated] lines from the mechanical source — e.g. `ls <workstream-root>/00_SOT/`;
               for system-level protocols, the reading guide of the cross-workstream knowledge base
               (structural anchor: that guide's own entry heading)
  [manual] lines the enumeration cannot see yet, each with a reason
```

Keep the two labels separate. Point, don't dump (progressive disclosure).

## Unlanded Directions

Directions **raised but never landed** in any file. Distinct from Development Directions (§9): a development direction is forward-looking; an unlanded direction was already said — original-voice anchor required — and never reached disk. A non-anchored future idea belongs in §9, not here.

```text
UNLANDED_DIRECTIONS=
  - <direction> — <source-file> @ <YYYY-MM-DD[THH:MM[:SS]]> — quote: "<verbatim fragment>"
  Checked: <what was actually searched — the current window's transcript, the keywords used>
  Not checked: <the unindexed or unsearched remainder>
```

When permitted, the judgment surface includes the current transcript (closure sweep step in `references/handoff-method.md` §2). `NONE` is legal only with the Checked / Not checked record — a bare `NONE` is a silent disclaimer and the lint warns on it; absence of entries itself is never verifiable.

## Method Increment · Evolution Kernel · Progress Axis

- `METHOD_INCREMENT=` — numbered entries (A1 / B1 / C1 …) under the three categories; each ends with its exit (`⇒ G.N` or `NOT_LANDED=…`). Use the action, replacement, boundary and outcome from SKILL.md *Method increment*. Keep method text once.
- `EVOLUTION_KERNEL` — K-items, each with an on-disk `.py` / `.sh` mechanism path, a recompute command, or a refutation command; within the item budget.
- `PROGRESS_AXIS=` — the verbatim output of `scripts/handoff_readout.py`, pasted after the last edit; never written by hand.

## 1. Mission and Success Standard

Explain the project goal, this workstream's purpose, and what success ultimately means.

## 2. What Happened and Why

Summarize the meaningful session arc, turning points, discoveries, and reason for the current node.

## 3. Technical Route and Evolution

Describe the current technical route, how it evolved, important implementation details, alternatives tried, problems found, and why the present approach was chosen.

## 4. Current State

Separate as relevant:

- confirmed complete;
- executed;
- verified;
- reported but not reverified;
- incomplete;
- blocked;
- deferred;
- closed or superseded;
- unknown or conflicting.

State the current SOT and authority sources.

## 5. User Decisions, Authority, Priorities, and Boundaries

List, where applicable: **ADJUDICATED**, **AUTHORIZED**, **NOT_AUTHORIZED**, **REJECTED**, plus user priorities and durable boundaries.

Preserve important own-voice decisions and explain which model proposals were not adopted.

Copy predecessor words and withdrawal records unchanged. Append this window's exact lines. For a large block use USER_REQUIREMENTS_CANONICAL=path sha256=hex with anchored lines in a versioned text file and just the delta in the block. Inline decisive conditions and give direct access to the source. Keep interpretation outside the block. One record per line, no internal blank lines. A quote may carry one balanced parenthetical note and an optional + 粘贴件《title》 before the dash. Preserve both and the source anchor. A line of two or more em dashes separates records, with or without a label between dash runs; a line that is wholly one parenthetical is a note. A record may start with an ID such as R12, and its source may follow @ directly or sit on the next line starting with ——. Unrecognized lines are reported as HINT with line numbers and need review.

```text
USER_REQUIREMENTS_VERBATIM=
  「<the user's exact words>」 — <source> @ <timestamp>
  ——
  「<exact excerpt>」（节选，见原文） + 粘贴件《<title>》 — <source> @ <timestamp>
  [解读] <producer's reading, only if needed — never inside the quote line>
  删除：「<words being dropped>」 ⇐ 「<user's words dropping it>」 — <transcript path> @ <timestamp>
```

## 6. Facts and Evidence

For each load-bearing claim, give a resolvable source when available:

| Claim / purpose | Source or path | Identity / result | Verification status |
|---|---|---|---|

### Recompute block (whenever this handoff carries volatile readings)

Volatile objects carry no value in the text (SKILL.md *Facts and evidence discipline*); list the command that reads each at consumption time. A value quoted as an observation is marked as-of with its time and is not inherited:

> Values below are as-of-writing. Do not inherit them. Recompute with the commands in this block; if a command fails or returns something unaccounted for, that is a defect in this handoff.

```bash
one command per volatile reading
```

Sealed identities — frozen hashes, closed routes — are exempt; carry those values directly.

Also state the actual history/files checked and the inaccessible scope.

## 7. Problems, Failed Approaches, and Lessons

Keep only failures and lessons that affect future work. Explain failure cause and prevention, not merely that an attempt failed.

## 8. Current Problems and Next-Session Task Map

- Current problem to solve
- Why it matters now
- First work cycle: read/check/do/output
- Completion criteria
- Stop, HOLD, or decision conditions
- Next stage after completion

## 9. Development Directions

Separate future directions from current execution:

- promising branches;
- research or product opportunities;
- limits of the current route;
- trigger conditions for reopening closed routes;
- capabilities worth generalizing.

## 10. Materials and Upload Plan

### Required
- <file/source> — <purpose>

### As needed
- <file/source> — <purpose>

### Do not upload / superseded
- <file/source> — <why it should not anchor the receiver>

## 11. Risks, Conflicts, and Unknowns

Explain impact and recovery path. Do not manufacture risks for symmetry.

## 12. Copyable New-Session Opening (ship this with the handoff)

Use the opening in SKILL.md under Receiver activation and two authority axes. Ship it inside the handoff. Name the file, current task, permitted scope, any intake report, and actual receipt path. Refer to the single CLEARED_FIRST_ACTION. A newer veto stops the affected action. Recheck live authority before acting, asking or writing.

## Conditional Appendix — High-Risk / Irreversible Continuity

Include only when triggered:

- original authorized scope;
- exact executed scope and evidence;
- remaining scope and blocker;
- additional authorization not granted;
- affected-set universes;
- preserve / restore / rollback duties;
- executor/session/work-root continuity;
- parallel-writer or handover rule;
- HOLD conditions.

---

## Separate artifact — Receiver Outcome Receipt

**Do not embed this in the handoff.** The receiving session writes it after it has actually run or stopped the first work cycle. The producer's self-assessment cannot substitute for it.

```text
HANDOFF_ID=
RECEIVER_SESSION_OR_ROLE=
SOT_CONFLICT=YES|NO
OBSERVED_FAILURE_OR_GAIN=
```

A receipt evaluates receiving behaviour only. It must never retroactively edit the handoff, approve a mutation, or override user authority.

**Where it goes.** The producer names a concrete destination in the copyable opening (§12). Default for a file-persisted workstream: a `receipts/` directory beside that workstream's SOT, one file per receipt, named for the handoff it evaluates. An unnamed destination means no receipt.
