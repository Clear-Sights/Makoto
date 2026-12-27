# Makoto

Tells Claude Code when a file changed since it read it.

    src/limits.py changed since you read it:
    - CODE = 58
    + CODE = 731

Claude reads a file with its Read tool, then a helper, another session, a formatter or you change it. Claude Code says nothing until Claude
edits the same file, so it goes on with the old lines. [Measured](https://doi.org/10.5281/zenodo.24476817) on made-up tasks with a
small model: a file that changed during the job took passes from 32 of 100 to 9 of 100. That is the problem; how much Makoto itself
wins back is not measured.

    /plugin install makoto --marketplace Clear-Sights/Makoto

It never stops a tool or a message. It says a thing once, and is silent the rest of the time.

## The two other things it says

**A web address nothing gave it.** Claude wrote into a file an address that stood in no message, no tool's answer and no page it
fetched:

    In nothing you were shown, so maybe made up: https://… Open it or take it out.

**A step it named and didn't take.** When a long chat is shortened in the middle of a job, Claude sometimes ends on "Next is
`dates.py`" and stops there. It gets one more turn:

    You stopped with this undone: "Next is `dates.py`." The chat was shortened since the request. Go on if the request covers it.

Tried on 120 long made-up jobs with a small model, in chats set to be shortened early: 22 stopped half done. Makoto's rule marks 15 of
them and none of the 98 finished ones. Each of the 15 was taken up again from its stop three separate times, with the note: 35 of 45
were then finished and 10 passed every check; before the note, none had. Over all 120 jobs that would be about 41 passes in place of
38, for 7% more cost and 8% more time: too small a gain to be sure of.

## When it is silent

- Claude's own changes, where the call names the file. A command left running in the background is not known as its own.
- A change to lines Claude was never shown, lines only added or moved, a change of indent, and a file touched but the same.
- A file that was only run, listed, pasted or mentioned with @. It counts as read when its lines stood in a tool's answer, or Claude
  wrote them.
- An address without a path, an example address (`example.com`, `localhost`), and one that a helper wrote, or that stands only in the
  chat or a short command.
- A last answer with a question near its end, or with words like *you*, *if*, *wait* or *tell* from the step on; while something runs
  in the background; and in any chat that was not shortened since you last wrote.

More than ten changed lines in one note are not shown, only `read it again`. A shell command that changed files it does not name gets
one line with their names.

## Cost and limits

Where there is nothing to say, every request Claude Code sends is the same to the byte with Makoto and without, tried with a stand-in
for the model. A tool call or the end of a turn takes 20 to 50 ms longer, and half a second where Claude writes an address nothing gave it.

It looks at the first 256 KB of a file and of an answer, and not at lines of three characters or fewer. A changed line that also stands
elsewhere in the file is not noticed. It can't see a change until the next tool call or message. What Claude Code says by itself was
tried on versions 2.1.322 to 2.1.358, outside the interactive window.

It keeps one small file for each file read, with the lines that were shown, under `~/.claude/makoto_state` (`MAKOTO_STATE_DIR` moves
it); a session's folder goes when nothing was added to it for a month. The code is one file, `plugin/makoto.py`. It runs no program,
calls no model and uses no network. It needs Python 3.11 or later and Claude Code 2.1.275 or later; the third note was tried on 2.1.358.

**Off:** `claude plugin disable makoto`. **Tests:** `python3 -m pytest -q tests`. **Licence:** Apache-2.0; see LICENSE and NOTICE.

What changed in each version: `CHANGELOG.md`.
