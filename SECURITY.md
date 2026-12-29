# Security

**These tools run commands that they find in files.** Treat a handoff, its state file and its error ledger like code:

- `receive.py` and `state.py check` run every check in the state file. With `--ledger`, `state.py check` also runs every
  check in the ledger.
- `lint_handoff.py` and `receive.py` run the page's `DONE_WHEN` command, because a finish line has to fail before the work
  is done.
- `state.py add`, `state.py amend`, `state.py close` and `lessons.py climb` run the command that goes with the row.

Commands that obviously write are refused, but this only catches slips. It is no sandbox. Do not run these tools on
files from someone you do not trust.

What looks like a credential is blanked when words are taken from a session record, and a page that contains one is
refused. Both work by pattern and can miss one: read a page before you share it.

If you find a way to run code or expose a secret beyond what is described here, please report it through this
repository's private vulnerability reporting, not in a public issue.
