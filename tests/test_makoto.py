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

LIB, USER, MAIN = 'x = 1\n', 'import lib\n', 'import u\nprint(u.lib.x)\n'


def fake_srt(tmp):
    """Stands in for srt where it is not installed: runs the script unsandboxed and logs it, one line a call."""
    path = tmp / 'srt'
    path.write_text('#!/bin/sh\nprintf "%%s\\n" "$4" >> %s\nexec sh -c "$4"\n' % (tmp / 'srt-calls'))
    path.chmod(0o755)
    return path


def calls(tmp):
    log = tmp / 'srt-calls'
    return log.read_text().splitlines() if log.exists() else []


def send(tmp, event, **extra):
    command = HOOKS[event['hook_event_name']][0]['hooks'][0]['command']
    env = {k: v for k, v in os.environ.items() if not k.startswith('MAKOTO_')}
    env.update(CLAUDE_PLUGIN_ROOT=str(PLUGIN), MAKOTO_STATE_DIR=str(tmp / 'state'), PYTHONDONTWRITEBYTECODE='1',
               MAKOTO_SRT=str(tmp / 'srt'))
    env.update(extra)
    run = subprocess.run(['bash', '-c', command], input=json.dumps(event), env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


class Session:
    def __init__(self, tmp, files, git=False):
        self.tmp, self.cwd, self.clock = tmp, tmp / 'work', time.time() - 1000
        self.cwd.mkdir()
        fake_srt(tmp)
        for name, text in files.items():
            self.put(name, text)
        if git:
            for words in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
                subprocess.run(['git', *words], cwd=self.cwd, check=True)
        self.send('SessionStart')

    def send(self, name, **fields):
        return send(self.tmp, dict(hook_event_name=name, session_id='s', cwd=str(self.cwd), **fields))

    def put(self, path, text):
        (self.cwd / path).parent.mkdir(parents=True, exist_ok=True)
        (self.cwd / path).write_text(text, encoding='utf-8')
        self.clock += 10
        os.utime(self.cwd / path, (self.clock, self.clock))

    def stop(self, name='Stop', **fields):
        return self.send(name, last_assistant_message='Done', **fields)


def state_of(tmp):
    return json.loads(next((tmp / 'state').glob('*[0-9a-f].json')).read_text())


def test_only_the_session_start_and_the_final_answer_are_hooked():
    assert sorted(HOOKS) == ['SessionStart', 'Stop', 'SubagentStop']
    assert all(h['timeout'] >= 10 for g in HOOKS.values() for x in g for h in x['hooks'])


def test_nothing_changed_nothing_is_run_and_nothing_is_said(tmp_path):
    s = Session(tmp_path, {'lib.py': LIB, 'main.py': 'import lib\n'})
    assert s.stop() == {} and s.stop('SubagentStop') == {}
    assert calls(tmp_path) == []


def test_a_program_the_change_does_not_reach_is_not_run(tmp_path):
    s = Session(tmp_path, {'lib.py': LIB, 'main.py': 'import lib\n', 'other.py': 'print(1)\n', 'other_lib.py': 'y = 1\n'})
    s.put('lib.py', 'x = 2\n')
    assert s.stop() == {}
    ran = ''.join(calls(tmp_path))
    assert 'main.py' in ran and 'other.py' not in ran and 'other_lib.py' not in ran
    assert sorted(state_of(tmp_path)['ran']) == ['main.py']  # shown from its own state


def test_a_changed_program_that_passes_says_nothing(tmp_path):
    s = Session(tmp_path, {'main.py': 'print(1)\n'})
    s.put('main.py', 'print(2)\n')
    assert s.stop() == {}
    assert state_of(tmp_path)['ran']['main.py'][0] == 0


def test_a_failure_the_change_made_holds_the_answer_with_what_went_wrong_and_the_next_stop_is_let_through(tmp_path):
    s = Session(tmp_path, {'lib.py': LIB, 'u.py': USER, 'main.py': MAIN})
    s.put('lib.py', 'x = 1 / 0\n')
    held = s.stop()
    assert held['decision'] == 'block' and 'main.py' in held['reason'] and 'ZeroDivisionError' in held['reason']
    assert held['reason'].endswith('(run in a sandbox with no network)')
    assert s.stop(stop_hook_active=True) == {}
    assert state_of(tmp_path)['ran']['main.py'][0] == 1


def test_only_the_lines_the_change_made_the_run_say_are_returned(tmp_path):
    s = Session(tmp_path, {'main.py': 'print("loading the table")\nprint("done")\n'}, git=True)
    s.put('main.py', 'print("loading the table")\nraise ValueError("no column named size")\n')
    reason = s.stop()['reason']
    assert 'ValueError: no column named size' in reason and 'exit 1, 0 before the change' in reason
    assert 'loading the table' not in reason


def test_a_failure_the_program_had_before_the_change_is_not_the_changes(tmp_path):
    s = Session(tmp_path, {'main.py': 'import sys\nsys.exit("give it an argument")\n'}, git=True)
    s.put('main.py', 'import sys\nsys.exit("give it an argument")  # same\n')
    assert s.stop() == {}


def test_a_program_that_passed_on_these_very_files_is_not_run_again(tmp_path):
    s = Session(tmp_path, {'main.py': 'print(1)\n'})
    s.put('main.py', 'print(2)\n')
    s.stop('SubagentStop')
    s.stop()
    assert len(calls(tmp_path)) == 1
    s.put('main.py', 'print(3)\n')
    s.stop()
    assert len(calls(tmp_path)) == 2


def test_without_srt_nothing_happens(tmp_path):
    s = Session(tmp_path, {'main.py': 'print(1)\n'})
    s.put('main.py', 'print(1 / 0)\n')
    assert send(tmp_path, dict(hook_event_name='Stop', session_id='s', cwd=str(s.cwd)), MAKOTO_SRT=str(tmp_path / 'none')) == {}


def test_makoto_never_blocks_whatever_goes_wrong_inside_it(tmp_path):
    s = Session(tmp_path, {'main.py': 'print(1)\n'})
    assert send(tmp_path, dict(hook_event_name='Stop', cwd=str(s.cwd))) == {}  # no session id
    path = next((tmp_path / 'state').glob('*[0-9a-f].json'))
    path.write_text('{"files": 5, "ran": 5, "root": 5}')
    assert s.stop() == {}
    for raw in ('not json', '[]', ''):
        run = subprocess.run(['bash', '-c', HOOKS['Stop'][0]['hooks'][0]['command']], input=raw, capture_output=True,
                             text=True, env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(PLUGIN), MAKOTO_STATE_DIR=str(tmp_path)))
        assert run.returncode == 0 and json.loads(run.stdout) == {}


def test_the_tree_is_never_written(tmp_path):
    s = Session(tmp_path, {'main.py': 'print(1)\n'})
    s.put('main.py', 'open("made.txt", "w").write("x")\n')
    assert s.stop() == {}
    assert sorted(p.name for p in s.cwd.iterdir()) == ['main.py']


def test_the_budget_is_a_third_of_the_hooks_own_timeout():
    import sys
    sys.path.insert(0, str(PLUGIN))
    import makoto2
    assert makoto2.budget('Stop') == HOOKS['Stop'][0]['hooks'][0]['timeout'] / 3
    assert makoto2.budget('SubagentStop') == HOOKS['SubagentStop'][0]['hooks'][0]['timeout'] / 3


# ---------------------------------------------------------------- through the real sandbox, where srt is installed

needs_srt = pytest.mark.skipif(not SRT.is_file(), reason='srt is not installed here')


def real(tmp_path, files):
    s = Session(tmp_path, files)
    s.send = lambda name, **f: send(tmp_path, dict(hook_event_name=name, session_id='s', cwd=str(s.cwd), **f), MAKOTO_SRT=str(SRT))
    return s


@needs_srt
def test_the_sandbox_has_no_network_and_no_write_outside_its_copy(tmp_path):
    outside = tmp_path / 'outside.txt'
    program = ('import socket\nopen(%r, "w").write("x")\n' % str(outside)
               + 'socket.create_connection(("1.1.1.1", 53), timeout=2)\n')
    s = real(tmp_path, {'main.py': 'print(1)\n'})
    s.put('main.py', program)
    assert 'main.py' in s.stop()['reason']
    assert not outside.exists() and (s.cwd / 'main.py').read_text() == program


@needs_srt
def test_a_package_module_and_its_test_run_as_the_project_would(tmp_path):
    s = real(tmp_path, {'pkg/app/__init__.py': '', 'pkg/app/core.py': 'def price(x):\n    return x\n',
                        'pkg/tests/test_core.py': 'from app.core import price\n\n\ndef test_price():\n    assert price(2) == 2\n'})
    s.put('pkg/app/core.py', 'def price(x):\n    return x + 1\n')
    reason = s.stop()['reason']
    assert 'test_core.py' in reason and 'AssertionError' in reason and 'ModuleNotFoundError' not in reason
