"""score.py BRANCH...: for each branch, fetched and checked out apart, prints one JSON line: whether the hidden check of its task
passes on the tree the session pushed, and, for the makoto arm, what Makoto's own state file in that branch shows it ran."""
import glob, json, os, shutil, subprocess, sys, tempfile
here = os.path.dirname(os.path.abspath(__file__))
for branch in sys.argv[1:]:
    task, arm, i = branch.rsplit('/', 1)[1].rsplit('-', 2)
    top = tempfile.mkdtemp()
    got = subprocess.run(['git', 'fetch', '-q', 'origin', branch], capture_output=True, text=True)
    row = {'branch': branch, 'task': task, 'arm': arm, 'i': i}
    if got.returncode:
        row['error'] = 'no branch'
    else:
        subprocess.run(['git', 'worktree', 'add', '-q', '--detach', top, 'FETCH_HEAD'], check=True)
        check = subprocess.run([sys.executable, os.path.join(here, 'hidden', task + '.py')], cwd=top, capture_output=True, timeout=120)
        row['pass'] = check.returncode == 0
        states = glob.glob(os.path.join(top, '.claude/makoto/state/*[0-9a-f].json'))
        if states:
            ran = json.load(open(states[0])).get('ran', {})
            row['makoto_ran'] = {e: v[0] for e, v in ran.items()}
        subprocess.run(['git', 'worktree', 'remove', '--force', top], check=True)
    print(json.dumps(row))
