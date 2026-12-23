# Makoto

Makoto tells Claude Code when a file changed since it read it, with the lines that no longer hold, and when it wrote down a
web address that nothing gave it. It is meant to be a simple thing that helps a little: the rest of the time it says nothing
and costs next to nothing.

    /plugin install makoto --marketplace Clear-Sights/Makoto

    src/limits.py changed since you read it:
    - CODE = 58
    + CODE = 731

**Why:** after its ordinary Read, Claude Code does not tell the model that a file has changed (tried on 2.1.322, 2.1.328 and
2.1.356), so the old lines go on being used. It happens when a helper, another session, a formatter or you yourself change a
file while Claude works.

**When it speaks**

- After a tool call, or with your next message: a line it was shown is no longer in the file. Each change is told once.
- A shell command that changed files it does not name (a formatter, a switch of branch) gets one line with their names.
- A long change is named and not shown: `read it again`.
- Claude wrote a web address into a file, and it stood in no message, no tool's answer and no page Claude opened: `In nothing
  you were shown, so maybe made up: https://… Open it or take it out.` Each address is told once.

**When it is silent**

- Claude's own edits, and commands that name the file they change.
- A change to lines Claude was never shown, lines only added, and a file touched but the same.
- An address without a path, an example address (`example.com`, `localhost`), and an address a helper wrote.
- A file that was only run or listed. It counts as read when its lines stood in a tool's answer, or Claude wrote them.

**What it costs**, tried with a stand-in for the model: where nothing changed under it, every request Claude Code sent was the
same to the byte with Makoto and without, and a tool call took 20 to 50 ms longer.

**Limits:** it looks at the first 256 KB of a file and of an answer, and not at lines of three characters or fewer. A changed
line that also stands elsewhere in the file is not noticed. It can't see a change until the next tool call or message.

**State:** one small file for each file read, holding the lines that were shown, in a folder for each session and helper under
`~/.claude/makoto_state` (`MAKOTO_STATE_DIR` moves it); a folder not used for a month is removed. The code is
`plugin/makoto.py`. It runs no program, calls no model and uses no network.

# The check for unrun changes, off by default

Up to 6.6.1 Makoto did another job: it held the final answer while a changed file had not been run. On 57 real changes with
hidden tests it passed 26, against 28 and 27 without it, at 1.18 times the cost and 1.56 times the time, so it is off now.
`MAKOTO_HOLD=1` in the environment turns it on in place of the notice. All below is about that check (`plugin/makoto2.py`).

Makoto holds Claude Code's final answer while a file changed in the session, or a file that depends on it, has not
been run since. Where the Claude Code sandbox runtime is installed it runs the check itself, in a sandboxed copy, and
shows Claude a failure at once, so the answer is rarely held.

**Measured** (Claude Code 2.1.323, 40 fresh tasks a row, tasks built for these tests; the records are at the tag
`archive/research`). With the sandbox, against no Makoto and against 6.2.1, which had no sandboxed check:

<!-- sheet: Sandbox 6.5 -->
| tasks | model | without Makoto | 6.2.1 | 6.5 with sandbox | cost: 6.2.1; 6.5 | held answers per run: 6.2.1; 6.5 |
|---|---|---|---|---|---|---|
| Python: a change with 12 dependent files | Haiku | 23 of 40 | 36 of 40 | 39 of 40 | 1.20; 1.07 times | 0.93; 0 |
| Python: a change with 12 dependent files | Sonnet | 38 of 40 | 40 of 40 | 40 of 40 | 1.48; 1.09 times | 1.00; 0 |
| Python: an edit that fails only when run | Haiku | 26 of 40 | 34 of 40 | 33 of 40 | 1.22; 1.20 times | 0.10; 0.13 |
| Python: an edit that fails only when run | Sonnet | 13 of 40 | 39 of 40 | 40 of 40 | 1.59; 1.35 times | 1.00; 0 |
<!-- end of sheet: Sandbox 6.5 -->

- **Where it helps:** where the model would finish without running what it changed. In these tasks the goal says
  there is no need to run it.
- **Where it only costs:** where the model already runs its work. On the JavaScript tasks it added about a fifth to
  the cost and gained nothing.
- **Measured on Python and JavaScript tasks only.** Its rules are not tied to a language, but Go, Rust, Ruby and shell
  projects are covered by its unit tests alone.
- **What the sandboxed check sent in those runs** (read from the kept runs, 2026-11-29): on the tasks where an edit
  fails only when run, every run that got the failure note and no hold passed (46 of 46, both models); the hold fired
  in 5 runs, all on Haiku, and none of those passed.

It needs no git, edits nothing in your tree and calls no model.

## The map

Makoto's state is one map of the files under the working directory, and the commit the session began from (see State).

- **Node**, one per file: its size and modified time at session start, the start time of the last successful run
  that reached it, a failed flag, and a noted flag (set on an entry program an earlier note named), the hash of the last probe failure noted for it, and a named flag (set when a note has named it as an unchanged user of a changed file).
- **Link**, from a file to a file it depends on, read from the files' text and read again for files that change:
  - **uses**: an import-style line (`import`, `from`, `require`, `include`, `use`, `source`, `load`) names the other
    file's module path or base name;
  - **reads**: a quoted string names another project file by relative path or base name with extension;
  - **produced by**: the same, on a line with a write marker (`>`, `>>`, a `'w'` or `'a'` mode, `write`, `dump`,
    `save`, `to_csv`, `to_json`). The link points from the data file to the file that writes it.
  - **shell redirects**: in a shell file (extension `sh`, `bash` or `zsh`, or a shell shebang), an unquoted `> path`,
    `>> path` or `tee path` makes a produced-by link and an unquoted `< path` a reads link, when the path names a
    project file.

Two kinds of file are never run, so no program is asked to wait for a run of them:

- **data** (`.json`, `.jsonl`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.xml`): the link points the other way. A program
  it names by its path, from its own folder or from the top, depends on it: after a change to `package.json` with
  `"main": "index.js"`, a run of `index.js` is asked for, and that run checks it.
- **pages** (`.md`, `.rst`, `.txt`, `.html`, `.css`, `.svg`): what they name makes no link.

A run is not kept. A successful run stamps its start time on every node it reaches; a failed run sets their failed
flag. A run reaches the program it names and everything that program depends on, so a run of a script that reads
`out.json` reaches `out.json` and the script that writes it. A test runner with no program argument (pytest,
`python -m pytest`, go test, cargo test, jest, vitest, mocha, make, npm/yarn/pnpm run, test or start) reaches the
test files (a name containing `test` or `spec`, or a file under a folder named `test`, `tests`, `spec` or
`__tests__`) and everything they depend on, not every file; a changed file no test reaches stays demanded.

## What is demanded

- **changed**: files that differ from their session-start size or time, and new files.
- **demanded**: changed files that are runnable (a known interpreter's extension, or a `#!` line) or tied to another
  file by a uses or reads link, plus every file that reaches a changed file through links. A changed script is
  demanded even with no link. Pages, and data files no program reads, are not.
- **checked**: demanded files stamped after the latest change among the changed files they reach.

## What checks it

A run that succeeded. It failed when the tool call failed or its output holds an error marker (a Traceback,
`...Error:` at a line start, `exit=N`, `FAILED`, `panic:`, `command not found`, `No such file or directory`); a
failed run checks nothing and the message then says the file needs a run that succeeds.

## The message

One message names the demanded files not yet checked and the entry programs (files no other file depends on) that
reach them: `Not run since a change: lib.py, main.py, u1.py. Run main.py and read the output.`

- After a completed Write, Edit, MultiEdit or NotebookEdit it arrives as a note when the tree holds a new unchecked
  change and the entry programs it names include one that no earlier note in the session named; otherwise no note. A
  run that checks the change gets no note. Twelve changes whose runs are all the same entry program give one note; a
  new entry program gives another. A change made any other way (a shell command, a script) gets no plain note and is
  caught at the final answer: measured, a note there costs more and gains nothing.
- At the final answer (Stop, or a subagent's SubagentStop) it is a hold, once: a Stop that follows a hold
  (`stop_hook_active`) is let through.

It never blocks the user's prompt or session start, edits nothing in your tree and calls no model. The only
programs it runs are the probes below. Its only other block is an error in Makoto itself (unreadable input, state lock
busy, unwritable state), which names the error and the one way out.

When Makoto has run the program itself and it failed, the message also carries the last 15 lines of the output and
ends `(run in a sandbox with no network)`.

## Makoto runs the check itself

Where the Claude Code sandbox runtime (`srt`, the `@anthropic-ai/sandbox-runtime` package) is installed, Makoto runs
the check instead of asking Claude to:

- **When:** after any completed tool call that leaves an unchecked change, and at the final answer if one remains.
- **What it runs:** every entry program the message names (a file nothing else depends on) that a known interpreter
  (python3, node, ruby, perl, php, sh, bash; by extension or `#!` line) runs with no argument, whatever it imports.
  Programs run in the same relative directory as the session, in order, with input closed, and all of them together
  get 8 seconds.
- **In which sandbox:** one `srt` call, in a temporary copy of the tree (at most 20,000 files and 50 MB), deleted
  afterwards. The sandbox allows no network and no write outside the copy, so a probe cannot change your files or send
  anything out. The settings file it uses is deleted too.
- **A pass** (exit 0, no error marker) marks the files it reached as checked, silently.
- **A pass that printed nothing** shows nothing of the change: a file that only defines functions exits 0 whether
  its callers are right or wrong. Makoto does not then ask Claude for a run it has itself seen show nothing. It
  names the files at risk instead, at once: after any tool call, every file that uses a changed file, was not
  itself changed, and is unchecked or only silently run is named once, with the changed files it uses:
  `Not changed, but uses a changed file: app/rollup.py (app/core.py). Check each against the change.`
  Measured, every failure of this kind was such a file, and the note replaces the held final answer.
- **A fail** puts the output's last 15 lines in the message, ending `(run in a sandbox with no network)`: as a note
  after any tool call, once per distinct output, and in the hold at the final answer. **A failing test file** is
  reported only at the final answer: while a change is in progress, a test states what the code did before it.
  A program that needs the network (or anything else the sandbox blocks) fails there and is reported the same way.
- **When it does not probe,** and behaves exactly as without it (the note and the hold of "The message"): `srt` is
  not found or errors; the program has no known interpreter; the copy would pass the caps; the probe times out; or the
  tree changed while the probe ran (a result counts only for the tree it read).
- **Is it active?** It is when `srt` is installed: on `PATH`, or named by the environment variable `MAKOTO_SRT`.
  No setting turns it on or off. Install it with `npm install -g @anthropic-ai/sandbox-runtime`; it needs bubblewrap
  and socat on Linux.

## State

One JSON file per session, `~/.claude/makoto2_state/<sha256 of session id>.json`, written under a lock: the map, and
the commit that holds the tree as the session found it (none outside git). No list of runs, reads, notes or unpaid
files. It never grows with the session; its size is bounded by
the tree's files (at most 20,000, skipping only `.git`, `node_modules`, `__pycache__`, `.venv`, `venv` and `.Trash` by name, any folder that holds a
`CACHEDIR.TAG` file (a tool's cache, such as `.pytest_cache`),
and files git ignores) and their links. `MAKOTO_STATE_DIR` moves it; `MAKOTO_LOCK_SECONDS` (default 3) sets how long
a busy lock is waited for.

## What is measured

Each row is 40 fresh tasks (Claude Code 2.1.323). The tasks were built for these tests, so they show what Makoto
does on tasks of these kinds and no more. The records, and every `research/` folder this page names, are at the tag
`archive/research`. This version is 6.7.0; the newest one measured is 6.5.

**6.5 with the sandbox runtime installed,** against 6.2.1, which had no sandboxed check. These rows
are the merged 6.5.0's own run (`research/v650/`); the run before it, on the build it came from, agrees in every
cell (`research/downstream/`). The rows are the first table of this page (sheet `Sandbox 6.5` of `RESEARCH.xlsx`).

- **What the sandboxed check adds:** the final answer is no longer held and thrown away. Where running the entry
  program exercises the change, Makoto reports the failure itself; where a run shows nothing, it names the files
  that use the change and were not changed.
- **Why it is cheaper:** the cost of 6.2.1 was the hold. A held answer is written, thrown away and written again,
  with a round of runs in between. With the sandbox there is no such round: on the dependent-files tasks Haiku
  took 16.9 turns a run against 16.7 without Makoto and 19.9 under 6.2.1, and what is left of Makoto's cost is one
  note.
- **Earlier builds of the sandboxed check failed** and were not kept: one counted a silent exit 0 as a check with
  nothing said, and passed fewer tasks than no Makoto (`research/collect/`); two cost more than 6.2.1 in one cell
  (`research/observed/`, `research/quiet/`). 6.4.0 kept the hold for silent files (`research/testwait/`).
- **The note is sent only with the sandbox.** Without it the hold stays and names the same files, and the note then
  only added cost (`research/downstream/`).

**Without the sandbox runtime,** 6.5 behaves as 6.2.1. Measured on Sonnet in the same run (`research/v650/`):

<!-- sheet: No sandbox 6.5 -->
| tasks | without Makoto | 6.2.1 | 6.5 without sandbox | cost: 6.2.1; 6.5 |
|---|---|---|---|---|
| Python: a change with 12 dependent files | 38 of 40 | 40 of 40 | 40 of 40 | 1.48; 1.58 times |
| Python: an edit that fails only when run | 13 of 40 | 39 of 40 | 39 of 40 | 1.59; 1.54 times |
<!-- end of sheet: No sandbox 6.5 -->

Makoto sent the same messages as 6.2.1 in every one of those runs; the cost differences are the model's own
variation from run to run. 6.2.1's own rows (`research/v621/` and `research/claims/`):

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

- **Where it helps:** where the model would finish without running what it changed. In these tasks the goal says
  there is no need to run it, and both models then skip the run.
- **Where it only costs:** where the model already gets it right, as on the JavaScript tasks. Makoto then adds about
  a fifth to the cost and gains nothing.
- **Not measured live:** Go, Rust, Ruby and shell projects, which only the unit tests cover; Opus; tasks whose goal
  does not discourage a run; the sandboxed check on anything but the two Python task kinds above.

## Limits

- **A large tree.** The start has 10 seconds. It reads files for links until 6 of them have passed; on a tree it
  cannot read in that time (16,590 files took 17.5 s to read in full, measured) the files not yet read are listed
  without links. A changed file there is still held; a change no longer reaches a user the start did not read. Before
  6.5.3 the start was cut off on such a tree and Makoto never acted.
- **A settings file that is not valid JSON** (`~/.claude/settings.json`) stops Claude Code from installing any plugin,
  this one among them; the install then says so.
- With the sandbox, a file whose run prints nothing is not held. If Claude changed such a file wrongly, nothing but
  the note on its unchanged users can catch it; no such failure occurred in the measured runs.
- A probe is a run with no argument in a copy: a program that needs arguments, input, the network or files outside the
  tree fails there, and what it prints is not a test of the real environment. Since 6.6.0 such a failure is sent only
  when the tree as the session found it (its git commit, uncommitted changes included) does not fail with the same
  exit and output; outside git every failure is sent, as before. Before 6.6.0 a `.sh` script that names bash ran under
  `sh`, and no program in the sandbox could make a temporary file.
- Literal paths only: a path built at run time, or a name that is not quoted (outside shell redirects), makes no link.
- Per file, not per function: any change to a file demands everything that depends on the file.
- A run is judged by the tool call (or the probe's exit code) and its output markers, not by what the program did.

## Install

Claude Code 2.1.275 or later, Python 3.11 or later, standard library only:

    /plugin install makoto --marketplace Clear-Sights/Makoto

Hooks (`plugin/hooks.json`): SessionStart and UserPromptSubmit (build the map, never block), PostToolUse and
PostToolUseFailure (stamp runs; the note; the probe after PostToolUse, timeout 20 seconds), Stop and SubagentStop (the
probe and the hold, timeout 20 seconds).

## Disable

    claude plugin disable makoto

## Tests

    python3 -m pytest -q tests

`tests/test_changed.py` drives the notice and `tests/test_makoto.py` the check, both through the hooks.json command on real
temporary directories. License: Apache-2.0; see LICENSE and NOTICE.
