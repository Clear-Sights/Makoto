"""Makoto: holds a final answer while a file changed this session, or a file that depends on it, has not been run since.

Live entry: cd "${CLAUDE_PLUGIN_ROOT}" && python3 -m makoto2 (hooks.json): one native Claude Code hook event
on stdin, one JSON response on stdout. Hooks: SessionStart, UserPromptSubmit, PostToolUse, PostToolUseFailure, Stop,
SubagentStop.

State per session (one JSON file under a lock in MAKOTO_STATE_DIR): the map, the base (the commit that holds the tree as
the session found it, None outside git) and where the shims' log of recorded runs is read up to, and nothing else. One node per file under
the cwd: its size and mtime at session start, the start time of the last successful run that reached it, a failed flag,
a noted flag (an entry program an earlier note named), and the names its text gives for links. Links, from a file to a file it depends on: uses (import-style
lines: import, from, require, include, use, source, load), reads (a quoted string naming a project file by relative
path or base name with extension) and produced by (the same on a line with a write marker; from the data file to the
file that writes it). Links are read again for files that change. A run stamps its start time on every node it reaches
(a failed run sets the failed flag) and is forgotten, so the state is bounded by the tree.
Sets, computed without a test of their size (see sets):
  changed   = nodes that differ from their session-start size or time, and new files;
  demanded  = changed nodes that are runnable (interpreter extension or shebang) or linked by uses or reads, plus every
              node that reaches one through links;
  checked   = demanded nodes stamped after the latest change among the changed nodes they reach.
A run reaches the program it names plus what that depends on; a test runner with no program argument reaches the test
files (name holds test or spec, or under a folder test, tests, spec, __tests__) and what they depend on. One message
names demanded minus checked and the entry programs (used by no file) that reach it: a note after any tool call, only when
an entry program it names was named by no earlier note (the noted flag, on the entry program's node); a hold at Stop or SubagentStop, once (stop_hook_active admits). An error in
Makoto blocks a final answer or tool step, names the error and the one way to disable Makoto.
Probe (collect): after a completed tool call that leaves unchecked nodes, and at the final answer if any remain, Makoto
runs the entry programs itself: one srt call (MAKOTO_SRT, else srt on PATH; none found or any error: no probe) running,
in a temporary copy of the tree with no network and writes only in the copy, each entry program that a known
interpreter runs with no argument, whatever it imports (the sandbox is the gate). A pass (exit 0, no error
marker) stamps the nodes it reaches, silently. A fail adds the last 15 lines of its output to the message: in a note
once per distinct output (the hash on the entry program's node), always in the hold. A timeout, or a program not probed,
leaves the note and hold as above. A result counts only if the tree is unchanged since the copy.
"""
import contextlib
import hashlib
import json
import os
import re
import shlex
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

STATE_DIR = '~/.claude/makoto2_state'
LOCK_SECONDS = 3.0
START_SECONDS = 6.0  # of the 10 the start is given (hooks.json): files not read for links by then are listed without links
BEGAN = time.monotonic()
MAX_FILES = 20000
MAX_READ = 262144
MAX_BYTES = 50 * 1024 * 1024
DISABLE = 'claude plugin disable makoto'
FINAL = ('Stop', 'SubagentStop')
HANDLED = FINAL + ('PostToolUse', 'PostToolUseFailure', 'SessionStart', 'UserPromptSubmit')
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


# ---------------------------------------------------------------- shell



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


# ---------------------------------------------------------------- state

@contextlib.contextmanager
def locked(path, wait):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    deadline = time.monotonic() + wait
    with open(path + '.lock', 'a+b') as stream:
        while True:
            try:
                if fcntl:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise TimeoutError('state lock busy')
                time.sleep(0.02)
        yield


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


# ---------------------------------------------------------------- map and sets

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


def refresh(state, files, begin=False):
    """The map for the files now: nodes kept, new files added (changed from the start), links read again for changed files.
    At the start, files are read for links only until START_SECONDS have passed since the hook began: on a tree too large
    to read in that time the rest are listed without links, so a changed file is still held and only the reach through
    the unread files is lost."""
    late = BEGAN + float(os.environ.get('MAKOTO_START_SECONDS', START_SECONDS)) if begin else float('inf')
    old, state['nodes'] = state['nodes'], {}
    for rel, stat in files.items():
        node = old.get(rel) or {'start': stat if begin else None, 'ran': 0, 'failed': False, 'noted': False, 'named': False, 'hash': ''}
        state['nodes'][rel] = node
        if begin or stat != node['start']:
            node.update(scan(os.path.join(state['root'], rel)) if time.monotonic() < late
                        else {'shebang': False, 'uses': [], 'quotes': [], 'writes': []})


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


SHIM = """#!/bin/sh
# Makoto: records that this run began and how it ended, then is the real %(name)s.
printf 'start\\t%%s\\t%%s\\t%%s\\t%%s\\n' "$$" "$(date +%%s%%N)" "$PWD" "$*" >> %(log)s
%(real)s "$@"
status=$?
printf 'end\\t%%s\\t%%s\\n' "$$" "$status" >> %(log)s
exit $status
"""


def shims(state, folder):
    """At session start: a shim for each known interpreter, first on the PATH of every command the session runs
    (through CLAUDE_ENV_FILE), so each run of a program, nested ones included, is recorded with its exit status."""
    os.makedirs(folder, exist_ok=True)
    log = os.path.join(folder, 'shim.log')
    for name in sorted(set(INTERPRETERS.values()) | {'python'}):
        real = shutil.which(name)
        if real and os.path.dirname(real) != folder:
            path = os.path.join(folder, name)
            with open(path, 'w') as stream:
                stream.write(SHIM % {'name': name, 'log': shlex.quote(log), 'real': shlex.quote(real)})
            os.chmod(path, 0o755)
    env = os.environ.get('CLAUDE_ENV_FILE')
    if env:
        with open(env, 'a') as stream:
            stream.write('export PATH=%s:"$PATH"\n' % shlex.quote(folder))
    state['log'], state['log_at'] = log, 0


def credit(state, files):
    """Stamp the nodes each recorded run reached that ended with exit 0: the run itself, not anything the model said."""
    log, nodes = state.get('log'), state['nodes']
    if not log or not os.path.exists(log):
        return
    with open(log, errors='replace') as stream:
        stream.seek(state.get('log_at', 0))
        lines = stream.read().splitlines()
        state['log_at'] = stream.tell()
    began, links = {}, lookup(nodes)[0]
    for line in lines:
        part = line.split('\t')
        if part[0] == 'start' and len(part) == 5:
            began[part[1]] = (int(part[2]), part[3], part[4].split())
        elif part[0] == 'end' and len(part) == 3 and part[1] in began and part[2] == '0':
            at, cwd, argv = began.pop(part[1])
            for word in argv[:2]:
                rel = os.path.relpath(os.path.join(cwd, word), state['root']).replace(os.sep, '/')
                if rel in files:
                    for reached in close({rel}, links):
                        nodes[reached]['ran'] = max(nodes[reached]['ran'], at)
                    break


def sets(state, files):
    """(unchecked, entries); no line here tests the size of a set."""
    nodes = state['nodes']
    links, users, linked = lookup(nodes)
    changed = {rel for rel in files if files[rel] != nodes[rel]['start']}
    runnable = {rel for rel, node in nodes.items() if node['shebang'] or rel.lower().endswith(SCRIPTS)}
    demanded = close(changed, users) & (linked | runnable)
    last = {rel: max(files[other][1] for other in close({rel}, links) & changed) for rel in demanded}
    unchecked = demanded - {rel for rel in demanded if nodes[rel]['ran'] > last[rel]}
    return unchecked, sorted(close(unchecked, users) - users.keys())


# ---------------------------------------------------------------- probe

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
        return min(h.get('timeout', 60) for g in json.load(stream)['hooks'][name] for h in g['hooks']) / 3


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


def probe(state, files, cwd, entries, quiet, seconds):
    """Run the entry programs that can be probed in one srt call, in a temporary copy of the tree. A pass stamps the nodes
    it reached, and the nodes of a pass that printed nothing are added to quiet: their run showed nothing of the change.
    Returns {entry program: last lines of its output} for the failures the change made: a program that fails with the
    same exit and output on the tree as the session found it (run there in a second srt call) is not one. A timeout, an error, a program
    that cannot be probed, or a tree that changed meanwhile gives no result for it."""
    root, nodes, srt = state['root'], state['nodes'], shutil.which(os.environ.get('MAKOTO_SRT') or 'srt')
    links = lookup(nodes)[0]
    reach = {e: close({e}, links) for e in entries}
    programs = {e: interpreter(root, e, nodes[e]) for e in entries}
    programs = {e: name for e, name in programs.items() if name}
    if not (srt and programs and len(files) < MAX_FILES and sum(info[0] for info in files.values()) <= MAX_BYTES):
        return {}
    start, here = time.time_ns(), os.path.relpath(cwd, root)
    here = '.' if here.startswith('..') else here

    def now(copy):
        for rel in files:
            os.makedirs(os.path.dirname(os.path.join(copy, rel)), exist_ok=True)
            shutil.copy2(os.path.join(root, rel), os.path.join(copy, rel))

    def found(copy):
        archive = subprocess.run(['git', '-C', root, 'archive', state['base']], capture_output=True, timeout=60,
                                 check=True).stdout
        subprocess.run(['tar', '-x', '-C', copy], input=archive, check=True, timeout=60)

    try:
        results = sandboxed(srt, root, now, here, programs, seconds)
        same = listing(root) == files
        bad = {e for e in results if broke(results[e])}
        before = sandboxed(srt, root, found, here, {e: programs[e] for e in bad}, seconds) if bad and state.get('base') else {}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return {}
    if not same:
        return {}
    for e, result in results.items():
        if not broke(result):
            for rel in reach[e]:
                nodes[rel].update(ran=start, failed=False)
            if not result[1].strip():  # Makoto does not ask the model for a run it has seen show nothing: downstream() names the files
                quiet.update(reach[e])
    return {e: what_went_wrong(results[e], before.get(e)) for e in sorted(bad)
            if before.get(e) != results[e]}  # the same exit and output before the change: not the change's failure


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


# ---------------------------------------------------------------- rule


def record(state, event):
    """Probe the entry programs a change leaves unchecked; return the note for the failures the change made (each
    distinct output once), or ''. Nothing the model ran or printed counts: only the tree and Makoto's own runs."""
    if event.get('hook_event_name') != 'PostToolUse':
        return ''
    root = state['root']
    files = listing(root)
    refresh(state, files)
    credit(state, files)
    unchecked, entries = sets(state, files)
    bad = probe(state, files, event.get('cwd') or root, entries, set(), budget('PostToolUse')) if unchecked else {}
    nodes = state['nodes']
    # A failing test waits for the final answer: mid-change it states what the code did before the change.
    new = [e for e in entries if e in bad and not TESTS.search(e.lower())
           and nodes[e]['hash'] != hashlib.sha256(bad[e].encode()).hexdigest()]
    for e in new:
        nodes[e]['hash'] = hashlib.sha256(bad[e].encode()).hexdigest()
    return failures({e: bad[e] for e in new}, entries).lstrip('\n') if new else ''


def respond(event, config):
    name = event.get('hook_event_name')
    if name not in HANDLED or not sys.platform.startswith('linux'):  # Linux only: one mechanism, no second path
        return {}
    if not isinstance(event.get('session_id'), str) or not event['session_id']:
        raise ValueError('missing session identity')
    path = os.path.join(config['state_dir'], hashlib.sha256(event['session_id'].encode()).hexdigest() + '.json')
    with locked(path, config['lock_seconds']):
        state = load(path)
        if name in ('SessionStart', 'UserPromptSubmit'):
            if 'nodes' not in state:
                root = event.get('cwd') or os.getcwd()
                state = {'root': root, 'nodes': {}, 'base': base_of(root)}
                refresh(state, listing(root), begin=True)
                shims(state, path + '.shims')
            state['last'] = time.time_ns()
            save(path, state)
            return {}
        if 'nodes' not in state:
            return {}
        if name in FINAL:
            if event.get('stop_hook_active'):
                return {}
            refresh(state, files := listing(state['root']))
            credit(state, files)
            unchecked, entries = sets(state, files)
            bad = probe(state, files, event.get('cwd') or state['root'], entries, set(), budget(name)) if unchecked else {}
            unchecked, entries = sets(state, files)
            save(path, state)
            return {'decision': 'block', 'reason': failures(bad, entries).lstrip('\n')} if bad else {}
        text = record(state, event)
        save(path, state)
    if text:
        return {'hookSpecificOutput': {'hookEventName': 'PostToolUse', 'additionalContext': text}}
    return {}


def infrastructure_block(event, error):
    if not isinstance(event, dict) or event.get('hook_event_name') not in FINAL + ('PostToolUse', 'PostToolUseFailure', None):
        return {}  # never block the user's own prompt or session start
    reason = ('makoto infrastructure error, step blocked: %s: %s. To disable Makoto run in a terminal: %s'
              % (type(error).__name__, error, DISABLE))
    return {'decision': 'block', 'reason': reason}


def main(raw, config):
    event = {}
    try:
        event = json.loads(raw)
        if not isinstance(event, dict) or not isinstance(event.get('hook_event_name'), str):
            raise ValueError('missing hook event')
        return respond(event, config)
    except Exception as error:
        return infrastructure_block(event, error)


def run():
    raw = ''
    try:
        raw = sys.stdin.read()
        config = {'state_dir': os.path.expanduser(os.environ.get('MAKOTO_STATE_DIR', STATE_DIR)),
                  'lock_seconds': float(os.environ.get('MAKOTO_LOCK_SECONDS', LOCK_SECONDS))}
        response = main(raw, config)
    except Exception as error:
        response = infrastructure_block({}, error)
    sys.stdout.write(json.dumps(response))
    return 0


if __name__ == '__main__':
    sys.exit(run())
