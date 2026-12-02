"""Makoto: at a final answer, runs the programs the session's changes reach, in a sandboxed copy, and speaks only if one fails.

Hooks (hooks.json): SessionStart records the files as the session found them (and the git commit that holds them); Stop and
SubagentStop run what changed. Nothing else is hooked: Makoto never touches a tool call, a prompt or the model's own runs, and
reads nothing the model says or prints.
At a final answer: changed files differ from the start (size or mtime), or are new. Links are read from the files' text (uses:
import-style lines; reads: a quoted project file name; produced by: the same on a line that writes). The entry programs
(nothing depends on them) that reach a change are run, and nothing else: one srt call (MAKOTO_SRT, else srt on PATH; none found:
nothing happens) runs each with no argument in a copy of the tree, no network, writes only in the copy. A program that failed
is run once more on the tree as the session found it (a git commit): the same exit and output there is not the change's
failure; the rest is returned, with the exit and the output lines that are new. Else nothing is returned.
State, one JSON file per session: the start listing, the base commit, and for each program Makoto ran its exit and the files it
saw (a program that passed and whose files are as it saw them is not run again). Any error in Makoto is silent: it never blocks.
A Stop that follows a hold (stop_hook_active) is let through.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

STATE_DIR = '~/.claude/makoto2_state'
MAX_FILES = 20000
MAX_READ = 262144
MAX_BYTES = 50 * 1024 * 1024
FINAL = ('Stop', 'SubagentStop')
INTERPRETERS = {'.py': 'python3', '.js': 'node', '.mjs': 'node', '.cjs': 'node', '.rb': 'ruby', '.pl': 'perl',
                '.php': 'php', '.sh': 'sh', '.bash': 'bash'}
SKIP_DIRS = frozenset(('.git', 'node_modules', '__pycache__', '.venv', 'venv'))  # other build output: only when git ignores it

ERROR = re.compile(r'Traceback \(most recent call last\)|^[\w.]+(?:Error|Exception):|\bexit(?:=|\s+code\s+)0*[1-9]|'
                   r'\bFAILED\b|panic:|command not found|No such file or directory', re.M)
KEYWORDS = r'(?:import|from|use|include(?:_once)?|require(?:_once|_relative)?|source|load)'
IMPORT = re.compile(r'^[ \t]*#?[ \t]*' + KEYWORDS + r'\b(.*)|\b' + KEYWORDS + r'\b[ \t]*\(?[ \t]*([\'"][^\'"\n]+[\'"])', re.M)
QUOTED = re.compile(r'[\'"]([^\'"\s]+\.\w+)[\'"]')
WRITES = re.compile(r'>|[\'"][wa][bt+]*[\'"]|\b(?:write\w*|dump\w*|save\w*|to_csv|to_json)\b')
SCRIPTS = ('.py', '.js', '.mjs', '.cjs', '.ts', '.sh', '.bash', '.zsh', '.rb', '.pl', '.php', '.lua', '.r', '.ps1',
           '.jl', '.tcl', '.awk')
TOKEN = re.compile(r'[\w@\-]+(?:[./][\w\-]+)*')
TESTS = re.compile(r'(?:^|/)(?:tests?|spec|__tests__)/|(?:test|spec)[^/]*$')
SHELL = re.compile(r'#!.*\b(?:ba|z|da|k)?sh\b')
OPERAND = r'([^\s\'"<>|&;()$`]+)(?=[\s;|&)]|$)'  # an unquoted path
SHELL_WRITES = re.compile(r'(?:>>?[ \t]*|\btee\b(?:[ \t]+-\w+)*[ \t]+)' + OPERAND)
SHELL_READS = re.compile(r'(?<!<)<(?![<(])[ \t]*' + OPERAND)
NOISE = frozenset(('import', 'as', 'from', 'static', 'crate', 'self', 'super', 'type'))


def listing(root):
    """{relative path: [size, mtime_ns]} of the files under root, at most MAX_FILES."""
    names = None
    if os.path.exists(os.path.join(root, '.git')):  # git only skips ignored files
        try:
            out = subprocess.run(['git', '-C', root, 'ls-files', '-co', '--exclude-standard', '-z'],
                                 capture_output=True, timeout=5, check=True).stdout.decode('utf-8', 'replace')
            names = [n for n in out.split('\0') if n and not set(n.split('/')[:-1]) & SKIP_DIRS]
        except (OSError, subprocess.SubprocessError):
            names = None
    if names is None:
        names = []
        for here, dirs, found in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            names.extend(os.path.relpath(os.path.join(here, f), root).replace(os.sep, '/') for f in found)
            if len(names) > MAX_FILES:
                break
    # A folder that holds CACHEDIR.TAG is a tool's cache (the Cache Directory Tagging Specification): not the user's files.
    caches = tuple(n[:-len('CACHEDIR.TAG')] for n in names if n.endswith('/CACHEDIR.TAG'))
    names = [n for n in names if not n.startswith(caches)] if caches else names
    result = {}
    for name in names[:MAX_FILES]:
        try:
            info = os.stat(os.path.join(root, name))
        except OSError:
            continue
        result[name] = [info.st_size, info.st_mtime_ns]
    return result


def scan(path):
    """The link-bearing parts of one file's text: a shebang flag and the names its lines give."""
    result = {'shebang': False, 'uses': [], 'quotes': [], 'writes': []}
    try:
        with open(path, 'rb') as stream:
            data = stream.read(MAX_READ)
    except OSError:
        return result
    if b'\0' in data[:1024]:
        return result
    text = data.decode('utf-8', 'replace')
    result['shebang'] = text.startswith('#!')
    names = [t for m in IMPORT.finditer(text) for t in TOKEN.findall(m.group(1) or m.group(2)) if t not in NOISE]
    result['uses'] = list(dict.fromkeys(names))[:200]
    shell = path.endswith(('.sh', '.bash', '.zsh')) or bool(SHELL.match(text))
    for line in text.splitlines():
        if shell and not line.lstrip().startswith('#'):
            result['writes'].extend(SHELL_WRITES.findall(line))
            result['quotes'].extend(SHELL_READS.findall(line))
        result['writes' if WRITES.search(line) else 'quotes'].extend(q[2:] if q.startswith('./') else q
                                                                      for q in QUOTED.findall(line))
    result['quotes'], result['writes'] = (list(dict.fromkeys(result[k]))[:200] for k in ('quotes', 'writes'))
    return result


def close(seeds, edges):
    """The seeds and everything reached from them along edges."""
    order, seen = list(seeds), set(seeds)
    for item in order:
        for other in edges.get(item, ()):
            if other not in seen:
                seen.add(other)
                order.append(other)
    return seen


def lookup(nodes):
    """(links, users, linked): from each file the files it depends on, the reverse, and the files tied by uses or reads."""
    index, named = {}, {}
    for rel in nodes:
        parts = os.path.splitext(rel)[0].split('/')
        parts = parts[:-1] if parts[-1] in ('__init__', 'index') else parts
        for i, _ in enumerate(parts):
            index.setdefault('/'.join(parts[i:]), []).append(rel)
        for i, _ in enumerate(rel.split('/')):
            named.setdefault('/'.join(rel.split('/')[i:]), []).append(rel)
    links, tied = {}, set()
    for rel, node in nodes.items():
        for name in node['uses']:
            for key in (name, os.path.splitext(name)[0], name.replace('.', '/')):
                tied.update((rel, other) for other in index.get(key, ()) if other != rel)
        tied.update((rel, other) for name in node['quotes'] for other in named.get(name, ()) if other != rel)
    produced = {(other, rel) for rel, node in nodes.items() for name in node['writes'] for other in named.get(name, ())
                if other != rel}
    for a, b in tied | produced:
        links.setdefault(a, set()).add(b)
    users = {}
    for a, b in tied | produced:
        users.setdefault(b, set()).add(a)
    return links, users, {x for pair in tied for x in pair}


def interpreter(root, rel, node):
    """The known interpreter that runs the file with no argument, or None: the one its shebang names, else the one
    of its extension (a .sh file that names bash runs under bash)."""
    name = None
    if node['shebang']:
        try:
            with open(os.path.join(root, rel), 'rb') as stream:
                words = stream.readline(200).decode('utf-8', 'replace')[2:].split()
        except OSError:
            words = []
        words = words[1:] if words[:1] and os.path.basename(words[0]) == 'env' else words
        name = os.path.basename(words[0]) if words else ''
        name = 'python3' if name.startswith('python') else name if name in INTERPRETERS.values() else None
    name = name or INTERPRETERS.get(os.path.splitext(rel)[1].lower())
    return name if name and shutil.which(name) else None


def command(name, copy, rel):
    """The shell command that runs one entry program as its project would: a Python file sees every folder above it, so a
    module of a package resolves its own imports, and a Python test file runs under pytest when pytest is installed."""
    path = shlex.quote(os.path.join(copy, rel))
    if name != 'python3':
        return '%s %s' % (name, path)
    above = [os.path.join(copy, *rel.split('/')[:k]) for k in range(rel.count('/'), -1, -1)]
    runner = 'python3 -m pytest -q -p no:cacheprovider' if TESTS.search(rel.lower()) and shutil.which('pytest') else 'python3'
    return 'PYTHONPATH=%s %s %s' % (shlex.quote(os.pathsep.join(above)), runner, path)


def budget(name):
    """Seconds for each sandboxed run at hook NAME: a third of the time hooks.json gives that hook (copy the tree, run
    it, run the tree as it was), so the hook's own timeout is the one number."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hooks.json')) as stream:
        return min(h['timeout'] for g in json.load(stream)['hooks'][name] for h in g['hooks']) / 3


def sandboxed(srt, root, fill, here, programs, seconds):
    """{entry program: (exit code, output)} of one srt call running the programs, each with no argument, in a temporary
    copy named as the tree is, filled by fill(copy): no network, writes only in the copy and its own home and temporary
    folders, CI set, SECONDS in all. A program that did not end gives no result."""
    token, order, results = uuid.uuid4().hex, list(programs), {}
    top = tempfile.mkdtemp(prefix='makoto-')
    copy, home, scratch = (os.path.join(top, n) for n in (os.path.basename(root.rstrip(os.sep)) or 'tree', 'home', 'tmp'))
    settings = os.path.join(top, 'srt.json')
    try:
        for folder in (copy, home, scratch):
            os.makedirs(folder, exist_ok=True)
        fill(copy)
        os.makedirs(os.path.join(copy, here), exist_ok=True)
        with open(settings, 'w') as stream:
            json.dump({'network': {'allowedDomains': [], 'deniedDomains': []},
                       'filesystem': {'denyRead': [], 'allowWrite': [copy, home, scratch], 'denyWrite': []}}, stream)
        script = 'export TMPDIR=%s; cd %s || exit 1; ' % (  # srt sets its own TMPDIR, which does not exist
            shlex.quote(scratch), shlex.quote(os.path.join(copy, here))) + ''.join(
            "%s </dev/null 2>&1; printf '\\n%s %d %%s\\n' $?; " % (command(programs[e], copy, e), token, i)
            for i, e in enumerate(order))
        child = subprocess.Popen([srt, '--settings', settings, '-c', script], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                                 env={'PATH': os.environ.get('PATH', os.defpath), 'HOME': home, 'CI': 'true',
                                      'LANG': os.environ.get('LANG', 'C.UTF-8')})
        try:
            out = child.communicate(timeout=seconds)[0]
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            out = child.communicate()[0]
        text = out.decode('utf-8', 'replace').replace(copy, root)  # the output names the real tree, so a repeat is a repeat
        parts = re.split('\\nPREFIX (\\d+) (\\d+)\\n'.replace('PREFIX', token), text)
        for k in range(0, len(parts) - 2, 3):
            results[order[int(parts[k + 1])]] = (int(parts[k + 2]), parts[k].strip('\n'))
        return results
    finally:
        shutil.rmtree(top, ignore_errors=True)


def broke(result):
    """An exit code or an error marker in the output of one probed run."""
    code, text = result
    return bool(code or ERROR.search(text))


def base_of(root):
    """The commit that holds the tree as the session found it (tracked files, uncommitted changes included), or None
    outside git: what a failure is compared with."""
    try:
        made = subprocess.run(['git', '-C', root, 'stash', 'create'], capture_output=True, text=True, timeout=10)
        head = subprocess.run(['git', '-C', root, 'rev-parse', '-q', '--verify', 'HEAD'], capture_output=True,
                              text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return (made.stdout.strip() or head.stdout.strip()) if made.returncode == 0 and head.returncode == 0 else None


def what_went_wrong(after, before):
    """What the change made the run say: its exit, and each line of its output the run of the tree as it was did not
    give (all of it when that run gave no result)."""
    left = list(before[1].splitlines()) if before else []
    new = []
    for line in after[1].splitlines():
        if line in left:
            left.remove(line)
        elif line.strip():
            new.append(line)
    was = '' if before is None else ', %d before the change' % before[0]
    return 'exit %d%s; %s:\n%s' % (after[0], was, 'what its output says that it did not before' if before else
                                    'its output', '\n'.join(new))


def failures(bad, entries):
    return ''.join('\nA run of %s in a sandboxed copy failed: %s' % (e, bad[e])
                   for e in entries if e in bad) + ('\n(run in a sandbox with no network)' if bad else '')




def load(path):
    try:
        with open(path, encoding='utf-8') as stream:
            state = json.load(stream)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, state):
    temporary = path + '.tmp%d' % os.getpid()
    with open(temporary, 'w', encoding='utf-8') as stream:
        json.dump(state, stream)
    os.replace(temporary, path)


# ---------------------------------------------------------------- what the change reaches

def reached(root, files, start):
    """(entry programs a change reaches, {entry: nodes it reaches}): nothing else is ever run."""
    changed = {rel for rel in files if files[rel] != start.get(rel)}
    if not changed:
        return {}, {}
    nodes = {rel: scan(os.path.join(root, rel)) for rel in files}
    links, users, linked = lookup(nodes)
    runnable = {rel for rel, node in nodes.items() if node['shebang'] or rel.lower().endswith(SCRIPTS)}
    demanded = close(changed, users) & (linked | runnable)
    entries = sorted(close(demanded, users) - users.keys())
    programs = {e: interpreter(root, e, nodes[e]) for e in entries}
    return {e: n for e, n in programs.items() if n}, {e: close({e}, links) for e in entries}


def probe(state, files, cwd, seconds):
    """{entry program: what went wrong} for the programs the change reaches that failed because of it."""
    root, srt = state['root'], shutil.which(os.environ.get('MAKOTO_SRT') or 'srt')
    start = {rel: info for rel, info in state['files'].items()}
    programs, reach = reached(root, files, start)
    saw = {e: sorted([r, files.get(r)] for r in reach[e]) for e in programs}
    programs = {e: n for e, n in programs.items() if state['ran'].get(e) != [0, saw[e]]}  # passed on these very files: not again
    if not (srt and programs and len(files) < MAX_FILES and sum(info[0] for info in files.values()) <= MAX_BYTES):
        return {}
    here = os.path.relpath(cwd, root)
    here = '.' if here.startswith('..') else here

    def now(copy):
        for rel in files:
            os.makedirs(os.path.dirname(os.path.join(copy, rel)), exist_ok=True)
            shutil.copy2(os.path.join(root, rel), os.path.join(copy, rel))

    def found(copy):
        archive = subprocess.run(['git', '-C', root, 'archive', state['base']], capture_output=True, timeout=60,
                                 check=True).stdout
        subprocess.run(['tar', '-x', '-C', copy], input=archive, check=True, timeout=60)

    results = sandboxed(srt, root, now, here, programs, seconds)
    if listing(root) != files:  # a result counts only for the tree it read
        return {}
    bad = {e for e in results if broke(results[e])}
    before = sandboxed(srt, root, found, here, {e: programs[e] for e in bad}, seconds) if bad and state.get('base') else {}
    for e, result in results.items():
        state['ran'][e] = [result[0], saw[e]]
    return {e: what_went_wrong(results[e], before.get(e)) for e in sorted(bad) if before.get(e) != results[e]}


# ---------------------------------------------------------------- hooks

def respond(event, config):
    name = event.get('hook_event_name')
    if name not in ('SessionStart',) + FINAL or not sys.platform.startswith('linux') or not event.get('session_id'):
        return {}
    path = os.path.join(config['state_dir'], hashlib.sha256(event['session_id'].encode()).hexdigest() + '.json')
    root = event.get('cwd') or os.getcwd()
    if name == 'SessionStart':
        if not os.path.exists(path):
            os.makedirs(config['state_dir'], exist_ok=True)
            save(path, {'root': root, 'files': listing(root), 'base': base_of(root), 'ran': {}})
        return {}
    state = load(path)
    if 'files' not in state or event.get('stop_hook_active'):
        return {}
    bad = probe(state, listing(state['root']), root, budget(name))
    save(path, state)
    if not bad:
        return {}
    return {'decision': 'block', 'reason': failures(bad, sorted(bad)).lstrip('\n')}


def main(raw, config):
    try:
        event = json.loads(raw)
        return respond(event, config) if isinstance(event, dict) else {}
    except Exception:  # Makoto never blocks, whatever goes wrong inside it
        return {}


def run():
    try:
        config = {'state_dir': os.path.expanduser(os.environ.get('MAKOTO_STATE_DIR', STATE_DIR))}
        response = main(sys.stdin.read(), config)
    except Exception:
        response = {}
    sys.stdout.write(json.dumps(response))
    return 0


if __name__ == '__main__':
    sys.exit(run())
