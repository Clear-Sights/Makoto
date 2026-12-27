"""The changed-file notice, end to end through the hooks.json command (one subprocess per hook event), on real temp files."""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / 'plugin'
HOOKS = json.loads((PLUGIN / 'hooks.json').read_text(encoding='utf-8'))['hooks']
OLD, NEW = "CODE = 58\nNAME = 'alpha'\n", "CODE = 731\nNAME = 'alpha'\n"
TOLD = 'vals.py changed since you read it:\n- CODE = 58\n+ CODE = 731'


class Session:
    def __init__(self, tmp):
        self.tmp, self.cwd = tmp, tmp / 'work'
        self.cwd.mkdir()
        self.put('vals.py', OLD), self.put('use.py', 'x = 1\n')

    def put(self, name, text, ago=1000):
        """Write a file as something outside the session would: its time is AGO seconds back, 0 for now."""
        path = self.cwd / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        at = time.time_ns() - int(ago * 1e9)
        os.utime(path, ns=(at, at))
        return path

    def hook(self, name='PostToolUse', **fields):
        env = {k: v for k, v in os.environ.items() if not k.startswith('MAKOTO_')}
        env.update(CLAUDE_PLUGIN_ROOT=str(PLUGIN), MAKOTO_STATE_DIR=str(self.tmp / 'state'), PYTHONDONTWRITEBYTECODE='1')
        event = {'session_id': 's', 'cwd': str(self.cwd), 'duration_ms': 50, 'hook_event_name': name, **fields}
        run = subprocess.run(['bash', '-c', HOOKS[name][0]['hooks'][0]['command']], input=json.dumps(event), env=env, capture_output=True, text=True, timeout=30)
        assert run.returncode == 0 and not run.stderr, run.stderr
        if not run.stdout:
            return ''
        answer = json.loads(run.stdout)['hookSpecificOutput']
        assert answer['hookEventName'] == name
        return answer['additionalContext']

    def read(self, name='vals.py', **fields):
        path = self.cwd / name
        return self.hook(tool_name='Read', tool_input={'file_path': str(path)}, tool_response={'file': {'content': path.read_text(encoding='utf-8')}}, **fields)

    def bash(self, command='echo hi', out='', **fields):
        return self.hook(tool_name='Bash', tool_input={'command': command}, tool_response={'stdout': out}, **fields)


@pytest.fixture
def s(tmp_path):
    return Session(tmp_path)


def test_a_file_changed_after_a_read_is_told_once_with_its_lines(s):
    assert s.read() == ''
    s.put('vals.py', NEW, 500)
    assert s.bash() == TOLD
    assert s.bash() == ''


@pytest.mark.parametrize('command, out', [
    ('sed -n 1,3p vals.py', OLD), ('cat use.py vals.py', 'x = 1\n' + OLD), ('grep -rn CODE .', './vals.py:1:CODE = 58\n'),
    ('grep -n CODE vals.py', '1:CODE = 58\n'), ('cd ../work && head -1 vals.py', 'CODE = 58\n')])
def test_a_shell_read_counts(s, command, out):
    assert s.bash(command, out) == ''
    s.put('vals.py', NEW, 500)
    assert s.bash() == TOLD


def test_the_next_prompt_tells_what_changed_while_nobody_worked(s):
    s.read()
    s.put('vals.py', NEW, 500)
    assert s.hook('UserPromptSubmit', prompt='go on') == TOLD


def test_a_failed_command_is_heard_too(s):
    assert s.hook('PostToolUseFailure', tool_name='Bash', tool_input={'command': 'cat vals.py; false'}, error='Exit code 1\n' + OLD) == ''
    s.put('vals.py', NEW, 500)
    assert s.hook('PostToolUseFailure', tool_name='Bash', tool_input={'command': 'false'}, error='Exit code 1') == TOLD


def test_what_a_helper_changed_is_told_to_who_read_it(s):
    s.read()
    s.put('vals.py', NEW, 0)
    assert s.bash('sed -i s/58/731/ vals.py', agent_id='a1') == ''
    assert s.hook(tool_name='Agent', tool_input={'prompt': 'mend vals.py'}, tool_response={'content': 'done'}) == TOLD


def test_an_edit_goes_by_what_was_written(s):
    s.put('vals.py', NEW, 0)
    edit = dict(tool_name='Edit', tool_input={'file_path': str(s.cwd / 'vals.py'), 'old_string': 'CODE = 58', 'new_string': 'CODE = 731'})
    assert s.hook(**edit, tool_response={'originalFile': OLD}) == ''
    s.put('vals.py', OLD, 500)
    assert s.bash() == 'vals.py changed since you read it:\n- CODE = 731\n+ CODE = 58'


def test_an_edit_of_a_file_something_else_changed_tells_only_the_rest(s):
    s.read()
    s.put('vals.py', "CODE = 731\nNAME = 'beta'\n", 0)
    edit = dict(tool_name='Edit', tool_input={'file_path': str(s.cwd / 'vals.py'), 'old_string': "'alpha'", 'new_string': "'beta'"})
    assert s.hook(**edit, tool_response={'originalFile': NEW}) == TOLD


def test_a_line_it_told_is_watched_like_one_that_was_read(s):
    s.read()
    s.put('vals.py', NEW, 500)
    assert s.bash() == TOLD
    s.put('vals.py', NEW.replace('731', '900'), 400)
    assert s.bash() == 'vals.py changed since you read it:\n- CODE = 731\n+ CODE = 900'


@pytest.mark.parametrize('name', ['a b.py', 'app/[id]/page(1).tsx', 'c#/x.cs'])
def test_a_path_with_a_space_or_a_bracket(s, name):
    told = name + TOLD[len('vals.py'):]
    s.put(name, OLD), s.read(name)
    s.put(name, NEW, 500)
    assert s.bash() == told
    s.put(name, OLD), s.bash('cat "%s"' % name, OLD)
    s.put(name, NEW, 400)
    assert s.bash() == told


def test_reading_a_part_again_tells_what_changed_outside_it(s):
    s.read()
    s.put('vals.py', "CODE = 731\nNAME = 'beta'\n", 500)
    part = dict(tool_name='Read', tool_input={'file_path': str(s.cwd / 'vals.py'), 'offset': 1, 'limit': 1}, tool_response={'file': {'content': 'CODE = 731'}})
    assert s.hook(**part) == "vals.py changed since you read it:\n- NAME = 'alpha'\n+ NAME = 'beta'"
    silent(s, s.hook(**part))


@pytest.mark.parametrize('call', [
    dict(tool_name='Read', tool_input={'file_path': 'tests/test_vals.py'}, tool_response={'file': {'content': 'import vals'}}),
    dict(tool_name='Read', tool_input={'file_path': 'b/vals.py'}, tool_response={'file': {'content': 'other = 1'}}),
    dict(tool_name='Bash', tool_input={'command': 'sed -i s/1/2/ b/vals.py'}, tool_response={'stdout': ''}),
    dict(tool_name='Edit', tool_input={'file_path': 'b/vals.py', 'old_string': '', 'new_string': 'CODE\n=\n58\n'}, tool_response={})])
def test_a_call_on_another_file_hides_no_change(s, call):
    """Neither a like name nor lines that stand inside the changed one make a change its own."""
    s.put('tests/test_vals.py', 'import vals\n'), s.put('b/vals.py', 'other = 1\n')
    s.read()
    s.put('vals.py', NEW, 500)
    if 'file_path' in (given := dict(call['tool_input'])):
        given['file_path'] = str(s.cwd / given['file_path'])
    assert s.hook(**{**call, 'tool_input': given}) == TOLD


@pytest.mark.parametrize('new, own', [(')\n', True), ('', True), ('CODE = 58\n', True), ('zebra = 1\n', True), ('zebra = 1\n', False)])
def test_an_edit_hides_what_it_changed_and_nothing_else(s, new, own):
    text = OLD + 'last = (1)\n'
    s.put('vals.py', text), s.read()
    s.put('vals.py', (text if own else text.replace('58', '731')).replace('last = (1)\n', new), 0)
    given = {'file_path': str(s.cwd / 'vals.py'), 'old_string': 'last = (1)\n', 'new_string': new}
    assert s.hook(tool_name='Edit', tool_input=given, tool_response={}) == ('' if own else TOLD)


def test_silent_on_what_another_tool_wrote_for_it(s):
    s.read()
    s.put('vals.py', NEW, 0)
    silent(s, s.hook(tool_name='mcp__files__write', tool_input={'path': str(s.cwd / 'vals.py'), 'text': NEW}, tool_response='ok'))


def test_silent_where_a_line_was_only_pushed_down(s):
    s.read()
    s.put('vals.py', '# a long comment line\n' * 20000 + OLD, 500)
    silent(s)


def test_a_large_tree_and_answer_take_no_time(s):
    for i in range(300):
        s.put('src/pkg%d/m%d.py' % (i % 20, i), ''.join('value_%d_%d = 1\n' % (i, j) for j in range(300)))
    began = time.time()
    out = ''.join('src/pkg%d/m%d.py:%d:value_%d_%d = 1\n' % (i % 20, i, j + 1, i, j) for i in range(300) for j in range(20))
    assert s.bash('cd src && ls pkg0 pkg1 pkg2 && cd .. && grep -rn value src', out) == ''
    s.put('src/pkg0/m0.py', 'value_0_0 = 2\n', 500)
    assert s.bash() == 'src/pkg0/m0.py changed since you read it: read it again.'
    assert time.time() - began < 3


def test_a_file_that_is_gone(s):
    s.read()
    (s.cwd / 'vals.py').unlink()
    assert s.bash() == 'vals.py is gone since you read it.'
    assert s.bash() == ''


def test_a_file_that_is_no_text_any_more_is_not_called_gone(s):
    s.read()
    (s.cwd / 'vals.py').write_bytes(b'\0\1')
    os.utime(s.cwd / 'vals.py', (1, 1))
    assert s.bash() == 'vals.py changed since you read it: read it again.'


def test_a_command_that_names_no_file_gets_the_names_only(s):
    s.read()
    s.put('vals.py', NEW, 0)
    assert s.bash('python3 format_all.py') == 'Changed while that ran, and you had read them: vals.py.'


def test_a_large_change_is_named_and_not_shown(s):
    s.put('long.py', ''.join('value_%d = 1\n' % i for i in range(40)))
    s.read('long.py')
    s.put('long.py', ''.join('value_%d = 2\n' % i for i in range(40)), 500)
    assert s.bash() == 'long.py changed since you read it: read it again.'


def silent(s, *after):
    assert all(x == '' for x in after)
    assert s.bash() == ''


def test_silent_on_its_own_changes(s):
    s.read()
    s.put('vals.py', NEW, 0)
    silent(s, s.bash('sed -i s/58/731/ vals.py'))


def test_silent_where_what_was_read_still_stands(s):
    s.bash('head -1 vals.py', 'CODE = 58\n')
    s.put('vals.py', "CODE = 58\nNAME = 'beta'\nMORE = 1\n", 500)  # the line it was not shown changed, and one is new
    silent(s)


def test_silent_on_what_a_long_output_did_not_show(s):
    s.put('long.py', ''.join('value_%d = 1\n' % i for i in range(4000)))
    s.hook(tool_name='Bash', tool_input={'command': 'cat long.py'}, tool_response={'stdout': (s.cwd / 'long.py').read_text(), 'persistedOutputPath': '/x'})
    s.put('long.py', ''.join('value_%d = %d\n' % (i, i < 3000) for i in range(4000)), 600)
    assert s.bash() == ''
    s.put('long.py', ''.join('value_%d = %d\n' % (i, i > 0) for i in range(4000)), 500)
    assert s.bash() == 'long.py changed since you read it:\n- value_0 = 1\n+ value_0 = 0'


def test_a_line_that_stood_there_before_is_not_called_new(s):
    s.put('vals.py', OLD + 'CODE = 59\n'), s.bash('head -1 vals.py', 'CODE = 58\n')
    s.put('vals.py', "NAME = 'alpha'\nCODE = 59\n", 500)
    assert s.bash() == 'vals.py changed since you read it:\n- CODE = 58'


def test_silent_on_a_touched_file(s):
    s.read()
    s.put('vals.py', OLD, 0)
    silent(s, s.bash('git stash; git stash pop'))


def test_silent_on_a_file_only_run_or_named(s):
    s.bash('python3 vals.py', '58\n')
    s.put('vals.py', NEW, 500)
    silent(s)


def test_silent_after_it_read_the_new_file(s):
    s.read()
    s.put('vals.py', NEW, 500)
    silent(s, s.read())


def test_silent_on_what_another_session_read(s):
    s.read(session_id='other')
    s.put('vals.py', NEW, 500)
    silent(s)


def test_a_broken_event_or_state_costs_nothing(s):
    s.read()
    for kept in (s.tmp / 'state').rglob('*'):
        if kept.is_file():
            kept.write_text('{', encoding='utf-8')
    silent(s, s.hook(tool_name=None, tool_input=None), s.hook(cwd='/no/such/place', tool_name='Bash', tool_input={'command': "echo 'a"}))


def test_a_month_old_state_goes_and_nothing_else(s):
    s.read()
    mine, old, other = next((s.tmp / 'state').iterdir()), s.tmp / 'state' / ('a' * 32), s.tmp / 'state' / 'notes'
    for folder in (old, other):
        folder.mkdir()
        os.utime(folder, (1, 1))
    s.hook('UserPromptSubmit', prompt='go on')
    assert mine.exists() and other.exists() and not old.exists()


def rows(s, *given):
    """The session's transcript: (type, content) rows, as Claude Code writes them."""
    path = s.tmp / 'transcript.jsonl'
    path.write_text(''.join(json.dumps({'type': kind, 'message': {'content': content}, **more}) + '\n' for kind, content, more in given), encoding='utf-8')
    return {'transcript_path': str(path)}


def write(s, text, **fields):
    return s.hook(tool_name='Write', tool_input={'file_path': str(s.cwd / 'page.md'), 'content': text}, **fields)


def made_up(*addresses):
    return 'In nothing you were shown, so maybe made up: %s. Open it or take it out.' % ', '.join(addresses)


def test_an_address_the_model_made_up_is_told(s):
    own = rows(s, ('user', 'write the page', {}), ('assistant', [{'type': 'tool_use', 'input': {'content': 'https://made.dev/guide'}}], {}))
    assert write(s, 'See [the guide](https://made.dev/guide).\n', **own) == made_up('https://made.dev/guide')
    heredoc = "cat > page.md <<'E'\nhttps://made.dev/guide\nE"
    assert s.hook(tool_name='Bash', tool_input={'command': heredoc}, tool_response={'stdout': ''}, **own) == made_up('https://made.dev/guide')


@pytest.mark.parametrize('row', [
    ('user', 'link https://made.dev/guide there', {}),
    ('user', [{'type': 'tool_result', 'content': 'found: https://made.dev/guide.'}], {}),
    ('user', [{'type': 'tool_result', 'content': 'the page says hello'}], {'toolUseResult': {'code': 200, 'url': 'https://made.dev/guide'}})])
def test_silent_on_an_address_it_was_given_or_opened(s, row):
    assert write(s, 'https://made.dev/guide\n', **rows(s, row)) == ''


def test_a_page_that_did_not_open_does_not_count(s):
    missing = ('user', [{'type': 'tool_result', 'content': 'HTTP 404'}], {'toolUseResult': {'code': 404, 'url': 'https://made.dev/guide'}})
    assert write(s, 'https://made.dev/guide\n', **rows(s, missing)) == made_up('https://made.dev/guide')


@pytest.mark.parametrize('text', ['https://api.example.com/v1/x', 'http://localhost:80/x', 'http://127.0.0.1:8000/x', 'https://site.test/x', 'https://made.dev', 'https://{host}/x', 'https://made.dev/%s/x'])
def test_silent_on_an_address_meant_as_an_example(s, text):
    assert write(s, text + '\n', **rows(s, ('user', 'go', {}))) == ''


def test_silent_on_an_address_the_edit_found_there(s):
    edit = {'file_path': str(s.cwd / 'page.md'), 'old_string': 'https://made.dev/guide a', 'new_string': 'https://made.dev/guide b'}
    assert s.hook(tool_name='Edit', tool_input=edit, **rows(s, ('user', 'go', {}))) == ''


def test_silent_where_it_cannot_tell(s):
    assert write(s, 'https://made.dev/guide\n') == ''
    assert write(s, 'https://made.dev/guide\n', agent_id='a1', **rows(s, ('user', 'go', {}))) == ''
