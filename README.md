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

**The older check is gone.** Up to 6.6.1 Makoto held the final answer while a changed file had not been run. On 57 real changes
with hidden tests it passed 26, against 28 and 27 without it, at 1.18 times the cost and 1.56 times the time. Its code last stands
at the tag `v6.7.0`, its records at `archive/research`, and its results in `RESEARCH.xlsx`.

## Install

Claude Code 2.1.275 or later, Python 3.11 or later, standard library only:

    /plugin install makoto --marketplace Clear-Sights/Makoto

Hooks (`plugin/hooks.json`): UserPromptSubmit, PostToolUse and PostToolUseFailure. None of them can block.

## Disable

    claude plugin disable makoto

## Tests

    python3 -m pytest -q tests

`tests/test_changed.py` drives the notices through the hooks.json command on real temporary directories; `tests/test_results.py`
checks `RESEARCH.xlsx`. License: Apache-2.0; see LICENSE and NOTICE.
