#!/bin/sh
# The experiment's wrapper around the hook (not part of Makoto): runs it, then commits its state file so the run can be read from the branch.
cd "$CLAUDE_PROJECT_DIR" || exit 0
input=$(cat)
out=$(printf '%s' "$input" | MAKOTO_STATE_DIR="$CLAUDE_PROJECT_DIR/.claude/makoto/state" python3 .claude/makoto/makoto2.py)
mkdir -p .claude/makoto/state
{ date +%s; cat /tmp/exp7/setup.txt 2>&1; printf "event=%s out=%s\n" "$(printf %s "$input" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("hook_event_name"))')" "$out"; } >> .claude/makoto/state/trace.txt 2>&1
if [ -d .claude/makoto/state ]; then
  git add -f .claude/makoto/state >/dev/null 2>&1
  git -c user.name=exp -c user.email=exp@example.invalid commit -qm "makoto state" -- .claude/makoto/state >/dev/null 2>&1
  git push -q origin HEAD >/dev/null 2>&1
fi
printf '%s' "$out"
