"""build_arms.py RUN TASK ARM I: pushes one branch, exp7/RUN/TASK-ARM-I, holding the task's files and a .claude folder:
the same folder in both arms (the setup that installs srt, Makoto's files), with Makoto's hooks in settings.json only in arm 'makoto'.
Prints the branch name. The hidden checks are never in it."""
import json, os, shutil, subprocess, sys, tempfile
run, task, arm, i = sys.argv[1:5]
here = os.path.dirname(os.path.abspath(__file__))
branch = 'exp7/%s/%s-%s-%s' % (run, task, arm, i)
top = tempfile.mkdtemp()
shutil.copytree(os.path.join(here, 'tasks', task), top, dirs_exist_ok=True)
shutil.copytree(os.path.join(here, 'arm'), os.path.join(top, '.claude', 'makoto'))
cmd = lambda s, t: {'hooks': [{'type': 'command', 'command': 'sh "$CLAUDE_PROJECT_DIR/.claude/makoto/%s"' % s, 'timeout': t}]}
hooks = {'SessionStart': [cmd('setup.sh', 300)]}
if arm == 'makoto':
    hooks['SessionStart'].append(cmd('run.sh', 10))
    hooks['Stop'] = [cmd('run.sh', 600)]
    hooks['SubagentStop'] = [cmd('run.sh', 600)]
json.dump({'hooks': hooks}, open(os.path.join(top, '.claude', 'settings.json'), 'w'), indent=2)
open(os.path.join(top, '.gitignore'), 'w').write('__pycache__/\n.pytest_cache/\n')
env = dict(os.environ, GIT_AUTHOR_NAME='Clear Sights', GIT_COMMITTER_NAME='Clear Sights',
           GIT_AUTHOR_EMAIL='280555281+Clear-Sights@users.noreply.github.com', GIT_COMMITTER_EMAIL='280555281+Clear-Sights@users.noreply.github.com')
for words in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'task']):
    subprocess.run(['git', *words], cwd=top, check=True, env=env)
origin = subprocess.run(['git', 'remote', 'get-url', 'origin'], capture_output=True, text=True, check=True).stdout.strip()
subprocess.run(['git', 'push', '-q', origin, 'HEAD:refs/heads/' + branch], cwd=top, check=True)
shutil.rmtree(top)
print(branch)
