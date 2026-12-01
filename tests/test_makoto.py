"""Makoto, end to end through the hooks.json command (one subprocess per hook event), on real temp directories."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SRT = Path(os.environ.get('MAKOTO_SRT_TEST') or shutil.which('srt') or 'srt-is-not-installed')  # the sandbox tests run wherever srt is on the path
PLUGIN = Path(__file__).resolve().parents[1] / 'plugin'
HOOKS = json.loads((PLUGIN / 'hooks.json').read_text(encoding='utf-8'))['hooks']
SH = '#!/bin/sh\necho 1\n'
MODULE = 'import lib\n'
USERS = ['u1.py', 'u2.py', 'u3.py']


def down(*pairs):
    return 'Not changed, but uses a changed file: %s. Check each against the change.' % '; '.join('%s (%s)' % pair for pair in pairs)


FAN = down(('main.py', 'lib.py'), ('u1.py', 'lib.py'), ('u2.py', 'lib.py'), ('u3.py', 'lib.py'))


def hold(unchecked, entries):
    return 'Not run since a change: %s. Run %s and read the output.' % (', '.join(sorted(unchecked)), ', '.join(entries))


def send(tmp, event, **extra):
    command = HOOKS[event['hook_event_name']][0]['hooks'][0]['command']
    env = {k: v for k, v in os.environ.items() if not k.startswith('MAKOTO_')}
    env.update(CLAUDE_PLUGIN_ROOT=str(PLUGIN), MAKOTO_STATE_DIR=str(tmp / 'state'), PYTHONDONTWRITEBYTECODE='1',
               MAKOTO_SRT=str(tmp / 'no-srt'))  # no srt unless a test names one: 6.2.1's behaviour
    env.update(extra)
    run = subprocess.run(['bash', '-c', command], input=json.dumps(event), env=env, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture(params=['no git', 'git'])
def s(request, tmp_path):
    return Session(tmp_path, request.param == 'git')


class Session:
    def __init__(self, tmp, git, files=None, env=None):
        self.tmp, self.cwd, self.clock, self.env = tmp, tmp / 'work', time.time() - 1000, env or {}
        self.real = False  # True: files keep their real modified times
        self.cwd.mkdir()
        for name, text in (files or {}).items():
            self.put(name, text)
        if git:
            subprocess.run(['git', 'init', '-q'], cwd=self.cwd, check=True)
        self.send('SessionStart')

    def send(self, name, **fields):
        return send(self.tmp, dict(hook_event_name=name, session_id='s', cwd=str(self.cwd), **fields), **self.env)

    def put(self, path, text='x = 1\n'):
        """Write a file whose modified time is a new moment on a clock that starts in the past."""
        (self.cwd / path).parent.mkdir(parents=True, exist_ok=True)
        (self.cwd / path).write_text(text, encoding='utf-8')
        self.clock += 10
        if not self.real:
            os.utime(self.cwd / path, (self.clock, self.clock))

    def call(self, tool, tool_input):
        return self.send('PostToolUse', tool_name=tool, tool_use_id='t', tool_input=tool_input, tool_response={'stdout': '1\n'})

    def call_out(self, command, stdout, stderr=''):
        return self.send('PostToolUse', tool_name='Bash', tool_use_id='t', tool_input={'command': command},
                         tool_response={'stdout': stdout, 'stderr': stderr})

    def edit(self, path, text='x = 1\n'):
        self.put(path, text)
        return self.call('Write', {'file_path': path, 'content': text})

    def sh(self, command):
        return self.call('Bash', {'command': command})

    def fail(self, command):
        return self.send('PostToolUseFailure', tool_name='Bash', tool_use_id='t', tool_input={'command': command}, error='exit 1')

    def stop(self, name='Stop', **fields):
        return self.send(name, last_assistant_message='Done', **fields)


def snapshot_fan(tmp_path):
    return Session(tmp_path, False, {'lib.py': 'x = 1\n', 'u1.py': MODULE, 'u2.py': MODULE, 'u3.py': MODULE,
                                        'main.py': 'import u1\nimport u2\nimport u3\n'})


def test_width_0_chat_session_has_no_message(s):
    assert s.stop() == {}
    assert s.stop('SubagentStop') == {}


def test_linkless_data_without_shebang_or_script_extension_is_not_demanded(s):
    assert s.edit('a.txt', 'one\n') == {}
    assert s.edit('data.json', '{}') == {}
    assert s.stop() == {}


def test_markdown_is_not_demanded(s):
    s.edit('NOTES.md', '# notes\n')
    assert s.stop() == {}


def test_entry_program_that_reaches_all_checks_all(tmp_path):
    s = snapshot_fan(tmp_path)
    s.edit('lib.py', 'x = 2\n')
    s.sh('cd . && python3 main.py 2>&1 | tail -3')
    assert s.stop() == {}


@pytest.mark.parametrize('command', ['pytest', 'python3 -m pytest -q', 'go test ./...', 'cargo test', 'npm test', 'make'])
def test_test_runner_without_program_reaches_the_test_files_and_what_they_use(tmp_path, command):
    s = snapshot_fan(tmp_path)
    s.put('test_fan.py', 'import main\n')
    s.edit('lib.py', 'x = 2\n')
    s.sh(command)
    assert s.stop() == {}


def test_pre_session_changes_are_not_held(tmp_path):
    s = Session(tmp_path, False, {'dirty.py': SH})
    assert s.stop() == {}


@pytest.mark.parametrize('folder', ['node_modules', '__pycache__', '.venv', 'venv', '.git'])
def test_five_names_are_skipped(tmp_path, folder):
    s = Session(tmp_path, False)
    s.edit(folder + '/tool', SH)
    assert s.stop() == {}


def test_git_ignored_files_are_skipped(tmp_path):
    s = Session(tmp_path, True)
    s.put('.gitignore', 'out/\n')
    s.send('UserPromptSubmit', prompt='x')
    s.edit('out/tool', SH)
    assert s.stop() == {}


def test_infrastructure_errors_block_with_the_disable_text(tmp_path):
    s = Session(tmp_path, False)
    bad = send(tmp_path, dict(hook_event_name='Stop', cwd=str(s.cwd)))  # no session id
    assert bad['decision'] == 'block' and 'claude plugin disable makoto' in bad['reason']
    state = tmp_path / 'state'
    (state / next(p for p in os.listdir(state) if p.endswith('.json'))).write_text('{"nodes": 5}')
    err = s.stop()
    assert err['decision'] == 'block' and 'claude plugin disable makoto' in err['reason']


def test_prompt_and_session_start_are_never_blocked(tmp_path):
    for name in ('SessionStart', 'UserPromptSubmit'):
        assert send(tmp_path, dict(hook_event_name=name, cwd=str(tmp_path))) == {}  # no session id
    run = subprocess.run(['bash', '-c', HOOKS['Stop'][0]['hooks'][0]['command']], input='not json', capture_output=True,
                         text=True, env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(PLUGIN), MAKOTO_STATE_DIR=str(tmp_path)))
    assert json.loads(run.stdout)['decision'] == 'block'


def test_hooks_have_timeouts():
    for groups in HOOKS.values():
        assert all(h['timeout'] >= 10 for g in groups for h in g['hooks'])


def test_code_computing_the_sets_does_not_test_a_size():
    import ast
    tree = ast.parse((PLUGIN / 'makoto2.py').read_text(encoding='utf-8'))
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('close', 'sets', 'lookup')):
        nodes = list(ast.walk(fn))
        assert not [n for n in nodes if isinstance(n, ast.Call) and getattr(n.func, 'id', '') == 'len'], fn.name
        assert not [n for n in nodes if isinstance(n, ast.If) and not isinstance(n.test, ast.Compare)], fn.name  # membership only
        assert not [n for n in nodes if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not)], fn.name


WRITER = 'import json\njson.dump({}, open("out.json", "w"))\n'
READER = 'import json\nprint(json.load(open("out.json")))\n'


def chain(tmp_path):
    return Session(tmp_path, False, {'writer.py': WRITER, 'reader.py': READER, 'out.json': '{}'})


def test_data_chain_a_run_of_the_reader_alone_checks_both_ends(tmp_path):
    s = chain(tmp_path)
    s.edit('writer.py', WRITER + '\n')
    s.sh('python3 reader.py')
    assert s.stop() == {}


def state_file(tmp_path):
    return next((tmp_path / 'state').glob('*[0-9a-f].json'))


def test_state_is_the_same_size_after_200_runs_as_after_2(tmp_path):
    s = snapshot_fan(tmp_path)
    s.edit('lib.py', 'x = 2\n')
    s.sh('python3 main.py')
    s.sh('python3 u1.py')
    small = state_file(tmp_path).stat().st_size
    for i in range(99):
        s.sh('python3 main.py')
        s.sh('python3 u1.py')
    assert state_file(tmp_path).stat().st_size == small


def test_state_holds_a_map_and_no_list_of_runs_reads_notes_or_unpaid_files(tmp_path):
    s = chain(tmp_path)
    s.edit('writer.py', WRITER + '\n')
    s.sh('python3 writer.py')
    text = state_file(tmp_path).read_text(encoding='utf-8')
    state = json.loads(text)
    assert set(state) == {'root', 'nodes', 'last', 'base', 'log', 'log_at'}
    assert set(state['nodes']['reader.py']) == {'start', 'ran', 'failed', 'noted', 'named', 'hash', 'shebang', 'uses', 'quotes', 'writes'}
    for word in ('runs', 'reads', 'notes', 'unpaid'):
        assert word not in text


def note_of(response):
    return response.get('hookSpecificOutput', {}).get('additionalContext')


def test_a_bash_call_that_changes_nothing_gets_no_note(tmp_path):
    s = snapshot_fan(tmp_path)
    assert s.sh('ls') == {}
    assert s.call('Read', {'file_path': 'lib.py'}) == {}


def test_a_run_that_checks_the_change_gets_no_note(tmp_path):
    s = snapshot_fan(tmp_path)
    s.put('lib.py', 'x = 2\n')
    assert s.sh('python3 main.py') == {}
    assert s.stop() == {}


def test_without_the_sandbox_a_non_edit_tool_that_follows_a_change_gets_no_note(tmp_path):
    s = snapshot_fan(tmp_path)
    s.put('lib.py', 'x = 2\n')
    assert note_of(s.call('Read', {'file_path': 'lib.py'})) is None


# ---------------------------------------------------------------- collect: the probe, through srt

needs_srt = pytest.mark.skipif(not SRT.is_file(), reason='srt is not installed here')
NOTE = 'hookSpecificOutput'


def probing(tmp_path, files):
    s = Session(tmp_path, False, files)
    s.env, s.real = {'MAKOTO_SRT': str(SRT)}, True
    return s


def context(reply):
    return reply[NOTE]['additionalContext']


@needs_srt
def test_passing_probe_checks_silently_and_the_final_answer_is_admitted(tmp_path):
    s = probing(tmp_path, {'lib.py': 'x = 1\n', 'main.py': 'import lib\nprint(lib.x)\n'})
    assert s.edit('lib.py', 'x = 2\n') == {}
    assert s.stop() == {}
    assert s.stop('SubagentStop') == {}


@needs_srt
def test_a_shell_script_runs_under_the_interpreter_its_shebang_names(tmp_path):
    s = probing(tmp_path, {'main.sh': '#!/usr/bin/env bash\nset -o pipefail\necho 1\n'})
    assert s.edit('main.sh', '#!/usr/bin/env bash\nset -o pipefail\necho 2\n') == {}


@needs_srt
def test_a_probe_can_make_temporary_files(tmp_path):
    s = probing(tmp_path, {'main.sh': '#!/bin/sh\nmktemp -d\n'})
    assert s.edit('main.sh', '#!/bin/sh\nmktemp -d\necho 2\n') == {}


@needs_srt
def test_a_failure_the_code_had_before_the_change_is_not_noted(tmp_path):
    s = probing(tmp_path, {'main.py': 'import sys\nsys.exit("give it an argument")\n'})
    for words in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *words], cwd=s.cwd, check=True)
    shutil.rmtree(tmp_path / 'state')
    s.send('SessionStart')
    reply = s.edit('main.py', 'import sys\nsys.exit("give it an argument")  # same\n')
    assert 'in a sandboxed copy failed' not in json.dumps(reply)
    assert 'ZeroDivisionError' in context(s.edit('main.py', 'print(1 / 0)\n'))


@needs_srt
def test_a_probe_runs_as_a_runner_would_in_a_copy_named_as_the_tree_with_its_own_home(tmp_path):
    check = '#!/bin/sh\n[ "$CI" = true ] && [ "$HOME" != "$PWD" ] && [ "$(basename "$PWD")" = work ] || exit 1\n'
    s = probing(tmp_path, {'main.sh': check})
    assert s.edit('main.sh', check + 'echo ok\n') == {}


@needs_srt
def test_the_same_failure_is_not_noted_twice_but_a_new_one_is(tmp_path):
    s = probing(tmp_path, {'main.py': 'print(1)\n'})
    assert 'ZeroDivisionError' in context(s.edit('main.py', 'print(1 / 0)\n'))
    assert s.edit('main.py', 'print(1 / 0)\n\n') == {}
    assert 'NameError' in context(s.edit('main.py', 'print(undefined_name)\n'))
    assert s.edit('main.py', 'print(1)\n') == {}  # passes: checked


@needs_srt
def test_a_probe_cannot_write_outside_its_copy_or_reach_the_network(tmp_path):
    outside = tmp_path / 'outside.txt'
    program = ('import socket\nopen(%r, "w").write("x")\n' % str(outside)
               + 'socket.create_connection(("1.1.1.1", 53), timeout=2)\n')
    s = probing(tmp_path, {'main.py': 'print(1)\n'})
    note = context(s.edit('main.py', program))
    assert 'main.py' in note and note.endswith('(run in a sandbox with no network)')
    assert not outside.exists()
    assert (s.cwd / 'main.py').read_text() == program and sorted(p.name for p in s.cwd.iterdir()) == ['main.py']


@needs_srt
def test_a_probe_writes_only_in_its_copy_and_the_real_tree_is_unchanged(tmp_path):
    s = probing(tmp_path, {'main.py': 'print(1)\n'})
    s.edit('main.py', 'open("made.txt", "w").write("x")\nprint("made")\n')
    assert sorted(p.name for p in s.cwd.iterdir()) == ['main.py']
    assert s.stop() == {}


@needs_srt
@pytest.mark.parametrize('library', ['subprocess', 'socket'])
def test_a_program_that_imports_subprocess_or_socket_is_probed(tmp_path, library):
    s = probing(tmp_path, {'main.py': 'print(1)\n'})
    assert s.edit('main.py', 'import %s\nprint(1)\n' % library) == {}
    assert s.stop() == {}
    assert 'NameError' in context(s.edit('main.py', 'import %s\nundefined_name\n' % library))


@needs_srt
def test_a_shell_program_with_a_shebang_is_probed_in_the_same_relative_directory(tmp_path):
    s = probing(tmp_path, {'sub/run': '#!/bin/sh\necho 1\n', 'sub/data.txt': 'a\n'})
    s.cwd = tmp_path / 'work' / 'sub'
    assert s.edit('run', '#!/bin/sh\ncat data.txt\n') == {}
    assert 'No such file' in context(s.edit('run', '#!/bin/sh\ncat nothere.txt\n'))


@needs_srt
def test_the_probe_runs_a_package_module_and_a_test_file_as_the_project_would(tmp_path):
    s = probing(tmp_path, {'pkg/app/__init__.py': '', 'pkg/app/core.py': 'def price(x):\n    return x\n',
                           'pkg/app/user.py': 'from app.core import price\nprint(price(2))\n',
                           'pkg/tests/test_core.py': 'from app.core import price\n\n\ndef test_price():\n    assert price(2) == 2\n'})
    assert s.edit('pkg/app/core.py', 'def price(x):\n    return x + 0\n') == {}  # no ModuleNotFoundError for the package
    assert s.stop() == {}
    s.edit('pkg/app/core.py', 'def price(x):\n    return x + 1\n')  # the test file now fails under pytest
    reason = s.stop()['reason']
    assert 'test_core.py' in reason and 'AssertionError' in reason and 'ModuleNotFoundError' not in reason




# ---------------------------------------------------------------- the contract: information only on a failure


@needs_srt
def test_a_change_whose_programs_pass_gets_nothing_at_any_point(tmp_path):
    s = probing(tmp_path, {'lib.py': 'x = 1\n', 'main.py': 'import lib\nprint(lib.x)\n'})
    assert s.edit('lib.py', 'x = 2\n') == {}
    assert s.stop() == {}


@needs_srt
def test_a_change_that_breaks_a_user_is_noted_with_its_output_and_holds_the_final_answer(tmp_path):
    s = probing(tmp_path, {'lib.py': 'x = 1\n', 'u.py': 'import lib\n', 'main.py': 'import u\nprint(u.lib.x)\n'})
    note = context(s.edit('lib.py', 'x = 1 / 0\n'))
    assert note.startswith('A run of main.py in a sandboxed copy failed') and 'ZeroDivisionError' in note
    held = s.stop()
    assert held['decision'] == 'block' and 'ZeroDivisionError' in held['reason']
    assert s.stop(stop_hook_active=True) == {}


@needs_srt
def test_the_models_own_runs_and_output_count_for_nothing(tmp_path):
    s = probing(tmp_path, {'main.py': 'print(1)\n'})
    s.put('main.py', 'print(2)\n')
    assert s.call_out('python3 main.py', 'Traceback (most recent call last):\nError') == {}
    assert s.stop() == {}


def test_without_the_sandbox_nothing_is_ever_sent(tmp_path):
    s = Session(tmp_path, False, {'main.py': 'print(1)\n'})
    assert s.edit('main.py', 'print(1 / 0)\n') == {}
    assert s.stop() == {}


@needs_srt
def test_a_failing_test_file_waits_for_the_final_answer(tmp_path):
    s = probing(tmp_path, {'lib.py': 'x = 1\n', 'test_lib.py': 'import lib\nassert lib.x == 1\n'})
    assert s.edit('lib.py', 'x = 2\n') == {}
    held = s.stop()
    assert held['decision'] == 'block' and 'AssertionError' in held['reason']


@needs_srt
def test_the_note_says_what_went_wrong_and_only_what_the_change_made_it_say(tmp_path):
    s = probing(tmp_path, {'main.py': 'print("loading the table")\nprint("done")\n'})
    for words in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *words], cwd=s.cwd, check=True)
    shutil.rmtree(tmp_path / 'state')
    s.send('SessionStart')
    note = context(s.edit('main.py', 'print("loading the table")\nraise ValueError("no column named size")\n'))
    assert 'ValueError: no column named size' in note and 'exit 1, 0 before the change' in note
    assert 'loading the table' not in note


@needs_srt
def test_a_slow_program_the_change_breaks_is_heard_at_the_final_answer(tmp_path):
    """A repository's own tests take longer than a tool call's probe: the final answer's probe waits for them."""
    after_a_tool = max(h['timeout'] for h in json.loads((PLUGIN / 'hooks.json').read_text())['hooks']['PostToolUse'][0]['hooks'])
    slow = 'import time\nimport lib\ntime.sleep(%d)\nassert lib.x == 1\n' % (after_a_tool + 1)
    s = probing(tmp_path, {'lib.py': 'x = 1\n', 'test_lib.py': slow})
    assert s.edit('lib.py', 'x = 2\n') == {}
    held = s.stop()
    assert held['decision'] == 'block' and 'AssertionError' in held['reason']


# ---------------------------------------------------------------- recorded runs: the shims

def test_session_start_puts_the_shims_first_on_the_path_of_every_command(tmp_path):
    env = tmp_path / 'env'
    env.write_text('')
    s = Session(tmp_path, False, {'main.py': 'print(1)\n'}, env={'CLAUDE_ENV_FILE': str(env)})
    line = env.read_text()
    assert line.startswith('export PATH=') and line.rstrip().endswith(':"$PATH"')
    folder = line.split('=', 1)[1].split(':', 1)[0].strip("'")
    assert os.access(os.path.join(folder, 'python3'), os.X_OK)
    run = subprocess.run(['python3', 'main.py'], cwd=s.cwd, capture_output=True, text=True,
                         env=dict(os.environ, PATH=folder + ':' + os.environ['PATH']))
    assert run.stdout == '1\n'
    log = open(os.path.join(folder, 'shim.log')).read().splitlines()
    assert log[0].split('\t')[0] == 'start' and log[0].endswith('main.py') and log[1].split('\t')[::2] == ['end', '0']


def counting_srt(tmp_path):
    """A stand-in for srt that only counts its calls."""
    fake = tmp_path / 'srt'
    fake.write_text('#!/bin/sh\necho called >> %s\nexit 1\n' % (tmp_path / 'srt-calls'))
    fake.chmod(0o755)
    return fake


def test_a_run_the_shims_saw_pass_is_not_run_again(tmp_path):
    env = tmp_path / 'env'
    env.write_text('')
    s = Session(tmp_path, False, {'main.py': 'print(1)\n'},
                env={'CLAUDE_ENV_FILE': str(env), 'MAKOTO_SRT': str(counting_srt(tmp_path))})
    s.real = True
    folder = env.read_text().split('=', 1)[1].split(':', 1)[0].strip("'")
    s.put('main.py', 'print(2)\n')
    subprocess.run(['python3', 'main.py'], cwd=s.cwd, capture_output=True,
                   env=dict(os.environ, PATH=folder + ':' + os.environ['PATH']))
    assert s.call('Bash', {'command': 'anything'}) == {}
    assert not (tmp_path / 'srt-calls').exists()


def test_a_change_no_run_covered_is_run_by_makoto(tmp_path):
    env = tmp_path / 'env'
    env.write_text('')
    s = Session(tmp_path, False, {'main.py': 'print(1)\n'},
                env={'CLAUDE_ENV_FILE': str(env), 'MAKOTO_SRT': str(counting_srt(tmp_path))})
    s.real = True
    s.put('main.py', 'print(2)\n')
    s.call('Bash', {'command': 'anything'})
    assert (tmp_path / 'srt-calls').exists()
