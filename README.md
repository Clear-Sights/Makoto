# Makoto

Makoto 7 runs what a session changed, in a sandbox, and speaks only if that fails. When Claude gives its final answer
(Stop, or a subagent's SubagentStop), Makoto finds the programs the changed files reach, runs each in a sandboxed copy
of the tree, and if one fails because of the change, holds the answer once with what went wrong: the exit and the output
lines that are new against the same program run on the tree as the session found it. If nothing fails it says nothing,
and a program no change reaches is not run. Linux only; on any other system, or without `srt`, Makoto does nothing.

    /plugin install makoto --marketplace Clear-Sights/Makoto

It takes nothing from the model: it reads the tree and its own runs, never what Claude says, runs or prints. It cannot
act on the session by construction: it is hooked only on SessionStart (a record) and on the final answer, it writes
nothing in your tree, runs with no network and writes only in its copy, calls no model, and any error inside it is
silent (it never blocks). It needs `srt` (`npm install -g @anthropic-ai/sandbox-runtime`, with bubblewrap and socat),
on `PATH` or named by `MAKOTO_SRT`, and Python 3.11 or later, standard library only.

## What it runs

1. **Changed**: files that differ from their size or modified time at SessionStart, and new files. None: nothing runs.
2. **Reached**: links are read from the files' text. *uses*: an import-style line (`import`, `from`, `require`,
   `include`, `use`, `source`, `load`) names a file's module path or base name; *reads*: a quoted string names a project
   file; *produced by*: the same on a line that writes (`>`, `'w'`, `write`, `dump`, `save`, `to_csv`, `to_json`; shell
   redirects too). A changed file is demanded if it is runnable (a known extension or a `#!` line) or linked; so is every
   file that depends on one.
3. **Entry programs**: the demanded files nothing depends on, that a known interpreter (python3, node, ruby, perl, php,
   sh, bash; by extension or `#!` line) runs with no argument. A test file under pytest, when installed. Only these are run.
4. **One `srt` call** runs them in a temporary copy named like the tree (at most 20,000 files, 50 MB), in the same
   relative directory, input closed, `CI=true`, no network, writes only in the copy and its own home and temporary
   folders. The time is a third of the hook's own timeout in `hooks.json` (Stop and SubagentStop: 600 s), the one number.
5. **A failure** is run again on the tree as the session found it (its git commit, uncommitted changes included; outside
   git there is no such run). The same exit and output there is not the change's failure and is not sent. Anything else
   is sent: `A run of main.py in a sandboxed copy failed: exit 1, 0 before the change; what its output says that it did
   not before:` and the new lines, ending `(run in a sandbox with no network)`.
6. **The hold** is once: a Stop that follows a hold (`stop_hook_active`) is let through.
7. **Not run again**: a program that passed on files as they were is not run at the next final answer.
8. **Result not used** when the tree changed while it ran, or the copy would pass the caps, or a run timed out.

## State

One JSON file per session, `~/.claude/makoto2_state/<sha256 of session id>.json` (`MAKOTO_STATE_DIR` moves it): the
file listing at start, the base commit, and for each program Makoto ran, `[exit, [[file, [size, mtime]], ...]]`. It is the
record of what Makoto ran. Its size is bounded by the tree (at most 20,000 files; `.git`, `node_modules`,
`__pycache__`, `.venv`, `venv`, any folder with a `CACHEDIR.TAG`, and git-ignored files are skipped).

## Measured

**Version 7 is under test**, plain against Makoto 7 alone; no result is claimed here until it is in. What follows is
older: 40 fresh tasks a row (Claude Code 2.1.323), tasks built for these tests, records at the tag `archive/research`.
Versions 6.x also sent a note after tool calls and held answers with no failure; they are not 7.

<!-- sheet: Sandbox 6.5 -->
| tasks | model | without Makoto | 6.2.1 | 6.5 with sandbox | cost: 6.2.1; 6.5 | held answers per run: 6.2.1; 6.5 |
|---|---|---|---|---|---|---|
| Python: a change with 12 dependent files | Haiku | 23 of 40 | 36 of 40 | 39 of 40 | 1.20; 1.07 times | 0.93; 0 |
| Python: a change with 12 dependent files | Sonnet | 38 of 40 | 40 of 40 | 40 of 40 | 1.48; 1.09 times | 1.00; 0 |
| Python: an edit that fails only when run | Haiku | 26 of 40 | 34 of 40 | 33 of 40 | 1.22; 1.20 times | 0.10; 0.13 |
| Python: an edit that fails only when run | Sonnet | 13 of 40 | 39 of 40 | 40 of 40 | 1.59; 1.35 times | 1.00; 0 |
<!-- end of sheet: Sandbox 6.5 -->

<!-- sheet: No sandbox 6.5 -->
| tasks | without Makoto | 6.2.1 | 6.5 without sandbox | cost: 6.2.1; 6.5 |
|---|---|---|---|---|
| Python: a change with 12 dependent files | 38 of 40 | 40 of 40 | 40 of 40 | 1.48; 1.58 times |
| Python: an edit that fails only when run | 13 of 40 | 39 of 40 | 39 of 40 | 1.59; 1.54 times |
<!-- end of sheet: No sandbox 6.5 -->

<!-- sheet: Makoto 6.2.1 -->
| tasks | model | without Makoto | with Makoto | cost with Makoto |
|---|---|---|---|---|
| JavaScript: an edit that fails only when run | Haiku | 40 of 40 | 40 of 40 | 1.21 times |
| Python: a change with 12 dependent files | Haiku | 27 of 40 | 37 of 40 | 1.33 times |
| Python: a change with 12 dependent files | Sonnet | 28 of 40 | 40 of 40 | 1.57 times |
| Python: an edit that fails only when run | Haiku | 24 of 40 | 36 of 40 | 1.34 times |
| Python: an edit that fails only when run | Sonnet | 16 of 40 | 38 of 40 | 1.68 times |
| Python: one script writes a file another reads | Haiku | 6 of 40 | 19 of 40 | 1.44 times |
<!-- end of sheet: Makoto 6.2.1 -->

## Limits

- A program run with no argument in a copy: one that needs arguments, input, the network or files outside the tree fails
  there. Outside git, such a failure is sent as it is.
- Literal paths only: a path built at run time makes no link. Per file, not per function: a change to a file reaches
  everything that depends on the file.
- Not measured live: Go, Rust, Ruby and shell projects (unit tests only).
- A run is judged by its exit code and error markers in its output (a Traceback, `...Error:` at a line start, `FAILED`,
  `panic:`, `command not found`, `No such file or directory`).

## Disable

    claude plugin disable makoto

## Tests

    python3 -m pytest -q tests

`tests/test_makoto.py` drives the hooks.json command on real temporary directories with a stand-in for `srt`, and
through the real `srt` where it is installed. The code is `plugin/makoto2.py`. License: Apache-2.0; see LICENSE and NOTICE.
