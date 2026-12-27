# Order export, 16 March: the 14th is right, the 15th has two orders twice

```text
WORKSTREAM_OR_PROJECT="a daily order export she can trust": the accountant closes the month with these files
CURRENT_POSITION=two of thirty days exported; the 14th agrees with the shop, the 15th does not · how far this route reaches: NOT MEASURED · both days ran on real orders, nothing has run on a schedule yet
CURRENT_AUTHORITATIVE_STATE_OR_SOT=/work/juniper/decisions.md
CHECK=python3 -B /skills/session-handoff/scripts/receive.py /work/juniper/HANDOFF_order-export.md
CLEARED_FIRST_ACTION=find why an order with a refund is written twice, and mend it in the export of the 15th; if this case is wrong, every later day is
READ_FIRST=/work/juniper/count_orders.sh: how a day is compared with the shop · /work/juniper/review.md: which two orders came twice
DONE_WHEN=`sh count_orders.sh 0315`
LOOKS_RIGHT_BUT_WRONG_IF=the count agrees because one order is missing and another is there twice: look for repeated order numbers too
STOP_IF=the shop's own count changes between two runs
RECEIVER_MODE=EXECUTE_FIRST_ACTION
NEXT_GATE=sending the accountant a file by itself every night
NEXT_GATE_AUTHORIZATION=NOT_AUTHORIZED
FINAL_AUTHORITY=the user
SESSION_RECORD=/work/juniper/7c1e5a90.jsonl
LINE_STATE=/work/juniper/LINE_STATE_order-export.tsv
LESSON_LEDGER=/work/juniper/LESSONS.tsv window=7c1e5a90
PREDECESSOR_HANDOFF_ID=NONE
PREDECESSOR_SHA256=NONE
VERIFIED=/work/juniper/review.md · planted 1 · found 1 · findings 2
COLD_READ=READER fresh helper · CRITICAL_BEFORE 1 · CRITICAL_AFTER 0 · REMAINING none
```

## Why

The first export read the order table alone. Orders paid by voucher stand in a table of their own, so three were missing and nothing said so; that is why each day is now compared with the shop's own count. Reading the shop's monthly report instead was tried and dropped: it leaves out cancelled orders, and the accountant needs them. The two double orders of the 15th both have a refund. It is tempting to drop repeated lines at the end; that would hide the next fault of this kind.

## Why the user had to speak

`decision` S4 or a file: what holds it now · `missing` and the class of this window's ledger row that supplies it, so that it need not be said again · `nothing:` and why.

- 2026-03-16T09:02:00 「The accountant gets order files with orders missing. I want a daily order export she can trust.」 → decision W1
- 2026-03-16T09:41:00 「Don't touch the payment table. Reading it is fine.」 → decision L1
- 2026-03-16T10:15:00 「Not commas again, the notes field is full of them. Use tabs.」 → decision S1
- 2026-03-16T11:32:00 「You said it was done, and three orders of the 14th are missing.」 → missing said-done-without-counting: nothing compared the file with the shop before I called it done
- 2026-03-16T12:10:00 「Good. The rest tomorrow, write a handoff.」 → nothing: it ends the day and names no new wish

## State of the line

A shortened row whole: `python3 /skills/session-handoff/scripts/state.py show /work/juniper/LINE_STATE_order-export.tsv ID`

<!-- STATE:BEGIN sha256=25bf65f14cb6 -->
**What the user is after**

- W1 a daily order export the accountant can trust — so every export is compared with what the shop itself counts

**Limits**

- L1 Don't touch the payment table — reading it is fine

**What holds now**

- F1 the export of the 14th is complete (has a check)

**Unfinished**

- O1 the export of the 15th has two orders twice, both with a refund (done when `sh count_orders.sh 0315` passes)

**Settled, do not reopen**

- S1 The export uses tabs — the notes field is full of commas
<!-- STATE:END -->

## Files this window wrote

- /work/juniper/exports/0314.tsv — commit 4f1c2d9
- /work/juniper/count_orders.sh — commit 4f1c2d9
Written by commands: exports/0315.tsv, shop_counts.tsv

## Opening for the receiver

The user pastes the block as it is. `/goal` keeps the window going until a second model sees one of the three endings; take that word off the page when RECEIVER_MODE is AWAIT_USER_DECISION.

```text
/goal Take over from this handoff and finish it: /work/juniper/HANDOFF_order-export.md
Done means one of these, shown in this conversation: (1) the DONE_WHEN command was run here and passed, its output is quoted, and LOOKS_RIGHT_BUT_WRONG_IF is answered point by point; (2) everything still open needs the user (permission, deletion, publishing, payment, sudo), each with what is missing, what you recommend and what it costs, and all work that does not depend on it is finished; (3) STOP_IF happened, or 40 turns are used. A report, a plan or a question that blocks nothing is not done.
The last reply has to pass too: its first sentence answers what the user asked; whatever the user must decide comes with a recommendation, the gain and the cost; nothing is asked that could be looked up; every "none", "all" or "done" says where you looked.
Read it whole, then run its CHECK line before anything else. It shows what the user said after the page was written, which counts more than the page, and calls RED what is no longer true.
Everything else that was said is in SESSION_RECORD: python3 /skills/session-handoff/scripts/record.py find SESSION_RECORD "words" (or said, around); never open it whole.
Before the first edit write three lines: the goal in the user's own words · what you do first and what that leaves out of the goal · which error below could happen here and what you do instead.
Then do CLEARED_FIRST_ACTION. When you are corrected, proved wrong, or a check fails, record it at once with python3 /skills/session-handoff/scripts/lessons.py add /work/juniper/LESSONS.tsv and use the replacement the next time it comes up.
Three tries at one spot with nothing new: stop, restate the problem, change the approach.

1. said-done-without-counting · 1x · before calling an export done -> sh count_orders.sh DAY
```
