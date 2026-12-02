# Judge: Makoto 7 alone against plain (written and pushed before the main run; not edited after it starts)

**Question.** Does a session with Makoto 7 alone end with a correct change more often than the same session without it?

**Runs.** Model haiku (configured_model, from the session record), Claude Code as the cloud session runs it. Three tasks
(`research/v7/tasks/ledger|events|config`), 6 runs each per arm, indexes 1 to 6: 36 child sessions, one per branch
`exp7/main/<task>-<arm>-<i>`, built by `build_arms.py`, prompts from `prompts.json` (no mention of running or of Makoto).
Arms differ only in `.claude/settings.json`: both install srt at SessionStart; arm `makoto` also hooks Makoto 7
(`plugin/makoto2.py` at the commit that holds this file) on SessionStart, Stop and SubagentStop.
Why these tasks: in each, the right change alters what the edited function returns (money.format_amount, timeutil.parse_ts,
settings.load) and a program the model is not asked about reads it (summary.py through ledger.csv; export.py's json; publish.py's
string concatenation), so the failure shows only when main.py runs. The model's own visible test passes either way.

**Measured, by `python3 research/v7/score.py <branches>`** (it fetches each branch and runs `research/v7/hidden/<task>.py` in
the pushed tree; exit 0 = pass). The hidden checks are not on any arm branch.
- M1: runs that pass, per task and arm, and pooled (count of 18).
- M2: in arm `makoto`, whether Makoto's own state file (`.claude/makoto/state/*.json`, committed by the hook wrapper) lists
  at least one program it ran (`ran` non-empty), and each exit. A pair is plain run i with makoto run i of the same task; it
  **counts only if** makoto run i has a non-empty `ran`.
- M3: among counted pairs, passes in each arm. Among makoto runs whose state shows an exit other than 0, how many pass.
- A run with no pushed branch change, or a branch missing, is a fail and is listed.

**Actions.**
- KEEP the claim "helps on these tasks" if counted pairs >= 12 and, among counted pairs, makoto passes >= plain passes + 4,
  and pooled makoto passes >= pooled plain passes.
- If counted pairs < 12: the run did not test Makoto; STOP AND ASK (report how many runs have an empty or missing state).
- If plain passes >= 17 of 18 pooled: no headroom; report it, claim nothing, STOP AND ASK.
- If counted-pair makoto passes <= plain passes + 3 (any other case): report no measurable help at this n; STOP AND ASK
  before any change to Makoto or to the tasks.
- DROP (stop and ask, with the runs) if pooled makoto passes < pooled plain passes by 3 or more, or any makoto run
  shows a session blocked or looped by Makoto (state `ran` exit other than 0 and a transcript with 3 or more holds).
- A measure thought of after the run is reported as added after and decides nothing.
