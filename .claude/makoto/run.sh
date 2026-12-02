#!/bin/sh
# The experiment's wrapper around the hook (not part of Makoto): runs it, then commits its state file so the run can be read from the branch.
cd "$CLAUDE_PROJECT_DIR" || exit 0
input=$(cat)
out=$(printf '%s' "$input" | MAKOTO_STATE_DIR="$CLAUDE_PROJECT_DIR/.claude/makoto/state" python3 .claude/makoto/makoto2.py)
if [ -d .claude/makoto/state ]; then
  git add -f .claude/makoto/state >/dev/null 2>&1
  git -c user.name=exp -c user.email=exp@example.invalid commit -qm "makoto state" -- .claude/makoto/state >/dev/null 2>&1
  git push -q origin HEAD >/dev/null 2>&1
fi
printf '%s' "$out"
