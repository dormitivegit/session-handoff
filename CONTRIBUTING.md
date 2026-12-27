# Contributing

- Run `python3 -B tests/run_tests.py` before you propose a change; it must end in `ALL PASS`. It takes one to a few
  minutes. `--quick` leaves out the switched-off runs.
- A change to a protection comes with a case that was red before it, and with a row in the `OFF` table of
  `tests/run_tests.py`, so that switching it off turns a test red.
- The most useful issues are real handoffs that were refused without reason, or that passed and still hurt the
  receiver. Remove private content before posting.

This repository is built from the maintainer's working copy. Accepted changes are made there and published again, so a
merged pull request may come back as part of a release commit.
