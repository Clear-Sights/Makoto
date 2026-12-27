# Changelog

## 6.8.1, 27 December 2026

Five faults in the note on a changed file:

- It is told too when the next file Claude reads or changes only has a like name: `tests/test_utils.py` after `utils.py`, or another
  folder's `__init__.py`.
- It is told too when Claude's next edit is in another file and its text happens to stand inside the changed line.
- A file that is no text any more is called changed, not gone.
- Where an output was too long and Claude was only shown its start, the rest no longer counts as read.
- A line that stood in the file before, but wasn't shown, is no longer given as the new one.

## 6.8.0, 27 December 2026

The note on a changed file had gaps:

- A second change to the same line is told too.
- Files with a space, a bracket or a `#` in their path are followed.
- Reading a part of a changed file again tells what changed outside that part.
- A line that was only pushed far down a big file is no longer called changed, and neither is a file that a connector wrote for Claude.

New: when a long chat was shortened in the middle of a job and Claude names its next step and stops there, it is told so and gets one
more turn, once for each shortening. The test of it is on the front page.

Gone: the older check, off since 6.7.0 (`MAKOTO_HOLD=1`). It held the final answer while a changed file had not been run. On 57 real
changes with hidden tests it passed 26, against 28 and 27 without it, at 1.18 times the cost. Its code and that result last stand at the
tag `v6.7.0`; `RESEARCH.xlsx` has its made-up tasks.

## 6.7.0, 23 December 2026

Makoto says when a file changed since Claude read it, and when Claude wrote a web address that nothing gave it. The older check is off.
