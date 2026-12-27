"""The notice on an answer that ends on work it names as still to do, in a chat that was shortened since the request."""
import json

import pytest

from test_changed import Session

ASK = {'type': 'user', 'message': {'role': 'user', 'content': 'Build all eight modules.'}}
RESULT = {'type': 'user', 'message': {'role': 'user', 'content': [{'tool_use_id': 't', 'type': 'tool_result', 'content': 'ok'}]}}
CUT = {'type': 'system', 'subtype': 'compact_boundary', 'content': 'Conversation compacted'}
SUMMARY = {'type': 'user', 'isCompactSummary': True, 'message': {'role': 'user', 'content': 'This session is being continued ...'}}
TOLD = {'type': 'attachment', 'attachment': {'type': 'hook_additional_context', 'hookEvent': 'Stop', 'content': ['You stopped ...']}}
SAID = '`alloc.py` is written and passes its check.\n\nNext is `dates.py`. I\'ll read `spec/05-dates.md` first.'


@pytest.fixture
def stop(tmp_path):
    session = Session(tmp_path)

    def stop(said, *rows, **fields):
        chat = tmp_path / 'chat.jsonl'
        chat.write_text(''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in rows), encoding='utf-8')
        return session.hook('Stop', last_assistant_message=said, transcript_path=str(chat), **fields)
    return stop


@pytest.mark.parametrize('said', [
    SAID,
    'Next up are `refs`, `canon` and `query`, each read from its spec, written, and checked in turn. `HANDOVER.toml` comes last.',
    '`refs` is in.\n\nStill to do: `canon` and `query`, then `HANDOVER.toml`. The column is not verified yet.',
    '**Remaining work:** `inline.py` and `refs.py`. Nothing has been committed.',
])
def test_it_speaks_when_the_answer_ends_on_work_not_done_after_a_cut(stop, said):
    told = stop(said, ASK, RESULT, CUT, SUMMARY, RESULT)
    assert told.startswith('You stopped with this undone: "') and told.count('\n') == 0


def test_it_quotes_the_words_from_the_step_on(stop):
    assert stop(SAID, ASK, CUT, SUMMARY) == (
        'You stopped with this undone: "Next is `dates.py`. I\'ll read `spec/05-dates.md` first." '
        'The chat was shortened since the request. Go on if the request covers it.')


@pytest.mark.parametrize('rows', [(ASK, RESULT), (ASK, CUT, SUMMARY, ASK), (ASK, CUT, SUMMARY, TOLD, RESULT)],
                         ids=['never shortened', 'the user wrote after the cut', 'told since the cut'])
def test_silent_without_a_cut_since_it_was_last_spoken_to(stop, rows):
    assert stop(SAID, *rows) == ''


def test_it_speaks_again_after_a_new_cut(stop):
    assert stop(SAID, ASK, CUT, SUMMARY, TOLD, RESULT, CUT, SUMMARY)


@pytest.mark.parametrize('said', [
    'All eight modules are written and pass.', '', 'Should I continue with `parse.py`? Next is `parse.py`.',
    "Tell me which one you want and I'll add it.", "The full suite is still running. I'll wait for it to finish.",
    'Next step is `a.py` or `b.py`. Tell me which.', "Everything is done. I'll leave the old file in place.",
    "If the name is taken, I'll use another.", 'Let me know whether to keep them.', 'It prints:\n```\nNext is b\n```', '> Next is `b.py`.',
])
def test_silent_when_done_or_when_it_is_the_users_turn(stop, said):
    assert stop(said, ASK, CUT, SUMMARY) == ''


def test_silent_while_something_runs_in_the_background(stop):
    assert stop(SAID, ASK, CUT, SUMMARY, background_tasks=[{'id': 'b1'}]) == ''
