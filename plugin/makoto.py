"""Makoto: says when a file changed since the session read it, with the lines that no longer hold, and when the session wrote
down a web address that stood in nothing it was shown. Otherwise it says nothing.

One hook event on stdin; at most one note on stdout. Kept for each session (and each helper in it): one small file for each file
read, holding the lines that were shown and the file's modified time then. A file whose time moved is compared: lines that were shown
and are gone are told once, unless the call that just ran is the one that changed them.
With MAKOTO_HOLD set, 6.6's check runs instead (makoto2.py).
"""
import hashlib
import json
import os
import re
import sys
import time

MOST = 262144  # bytes of a file or an output looked at
TOLD = 10      # changed lines one note shows; past that it only names the file
WIDE = 400     # characters of a line shown
EDITS = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
ADDRESS = re.compile(r'https?://[\w-]+(?:\.[\w-]+)+(?::\d+)?/[^\s<>"\'`)\]}|\\,;]+')  # with a path: a bare site is known or not
MADE_UP = re.compile(r'//(?:[\d.]+|[^/]*\bexample\.\w+|[^/]*\.(?:test|invalid|example|local|localhost))[:/]|[{$%]')  # meant as examples
WHOLE = ('Read', 'Write')  # after these it knows all it was shown of the file


def strings(value):
    if isinstance(value, dict):
        value = list(value.values())
    return [t for v in value for t in strings(v)] if isinstance(value, list) else [value] if isinstance(value, str) else []


def lines(path):
    """The file's lines that say something; None where there is no such text file."""
    try:
        with open(path, 'rb') as stream:
            data = stream.read(MOST)
    except OSError:
        return None
    return None if b'\0' in data else [t for t in (x.strip() for x in data.decode('utf-8', 'replace').splitlines()) if len(t) > 3]


def moved(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def keep(folder, path, shown, stamp):
    os.makedirs(folder, mode=0o700, exist_ok=True)
    place = os.path.join(folder, hashlib.sha256(path.encode()).hexdigest()[:32])
    with open('%s.%d' % (place, os.getpid()), 'w', encoding='utf-8') as stream:
        json.dump([path, stamp, shown], stream)
    os.replace(stream.name, place)


def change(gone, now, known):
    """Each line that is gone, and under it the new line most like it."""
    from difflib import get_close_matches
    new = [x for x in dict.fromkeys(now) if x not in known]
    return ''.join('\n- %s%s' % (line[:WIDE], ''.join('\n+ ' + x[:WIDE] for x in get_close_matches(line, new, 1))) for line in gone)


def shown_in(row, held):
    """Which of the addresses HELD a row of the transcript showed the session: not what the model wrote itself."""
    row = json.loads(row) if held else {}
    if row.get('type') in (None, 'assistant', 'call-started'):
        return set()
    page = row.get('toolUseResult')
    opened = str(page.get('url')) if isinstance(page, dict) and 200 <= int(page.get('code') or 0) < 400 else ''
    text = '\n'.join([opened] + strings((row.get('message') or {}).get('content') if 'message' in row else row))
    return {u for u in held if u in text}


def unsourced(event):
    """Addresses the call wrote into a file that stood in nothing the session was shown: no prompt, no tool's answer, no page it opened."""
    given, tool = event.get('tool_input') or {}, event.get('tool_name')
    if event.get('agent_id') or not (tool in EDITS or tool == 'Bash' and '<<' in str(given.get('command'))):
        return []  # a helper's own answers stand in no transcript a hook is given
    before = '\n'.join(strings({k: v for k, v in given.items() if k.startswith('old')}))
    left = {u.rstrip('.:*_') for u in ADDRESS.findall('\n'.join(strings(given))) if not MADE_UP.search(u)}
    left = {u for u in left if u not in before}
    for wait in (0, 0.5):  # the last answer may not be written down yet
        if left:
            time.sleep(wait)
            with open(event['transcript_path'], encoding='utf-8') as rows:
                for row in rows:
                    left -= shown_in(row, [u for u in left if u in row])
    return sorted(left)


def note(event, state):
    tool, cwd = event.get('tool_name'), event.get('cwd') or os.getcwd()
    given = '\n'.join(strings(event.get('tool_input')))
    began = time.time_ns() - int((event.get('duration_ms') or 0) + 100) * 1000000
    folder = os.path.join(state, hashlib.sha256(('%s %s' % (event.get('session_id'), event.get('agent_id'))).encode()).hexdigest()[:32])
    for old in os.scandir(state) if not tool and os.path.isdir(state) else ():  # with a message: folders no session used for a month go
        if re.fullmatch('[0-9a-f]{32}', old.name) and old.stat().st_mtime < time.time() - 30 * 86400:
            import shutil  # only here: a tenth of a call's time
            shutil.rmtree(old.path, ignore_errors=True)
    kept, said, ran, room = {}, [], [], TOLD
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as stream:
                path, stamp, shown = json.load(stream)
        except (OSError, ValueError):
            continue
        at = moved(path)
        if at != stamp:
            now = lines(path)
            still = set(now or ())
            replaced = [x.strip() for x in given.splitlines()] if tool in ('Edit', 'MultiEdit') else []  # its own part of an edited file
            gone = [x for x in shown if x not in still and not any(r and r in x for r in replaced)]
            here = os.path.relpath(path, cwd) if path.startswith(cwd + os.sep) else path
            during = at >= began
            named = os.path.basename(path) in given or not at and os.path.basename(os.path.dirname(path)) in given
            if not gone or named and (tool in WHOLE or tool == 'Bash' and (during or not at or not event.get('duration_ms'))):
                pass  # nothing it was shown is gone, or this call is the one that changed it
            elif now is None:
                said.append('%s is gone since you read it.' % here)
            elif during and tool == 'Bash':
                ran.append(here)
            else:
                said.append('%s changed since you read it%s' % (here, ':' + change(gone, now, set(shown)) if len(gone) <= room else ': read it again.'))
                room -= len(gone)
            shown = [x for x in shown if x in still]
            keep(folder, path, shown, at)
        kept[path] = shown
    answer = '' if tool in EDITS else '\n'.join(
        strings(event.get('tool_response') or event.get('error')))[:MOST]
    seen = {x.strip() for text in (given, answer) for x in text.splitlines()}
    seen |= {re.sub(r'^(\S*?[:-])?\d+[:\t-]', '', x).strip() for x in seen}
    word = re.compile(r'[\w.~/@+-]*\w')
    asked = {os.path.expanduser(w) for w in word.findall(given)} if tool else set()
    names = asked | {w for w in word.findall(answer) if tool and ('/' in w or '.' in w)}
    places = [cwd] + [p for p in (os.path.join(cwd, w) for w in asked) if os.path.isdir(p)]
    for path in {os.path.normpath(os.path.join(p, w)) for w in names for p in places}:
        if os.path.isfile(path):
            stamp, shown = moved(path), kept.get(path, [])
            had = set(shown)
            fresh = [x for x in dict.fromkeys(lines(path) or ()) if x in seen and x not in had]
            if fresh:
                keep(folder, path, shown + fresh, stamp)
    try:
        made = unsourced(event)
    except (OSError, ValueError, KeyError):
        made = []
    if made:
        said.append('In nothing you were shown, so maybe made up: %s. Open it or take it out.' % ', '.join(made[:TOLD]))
    return '\n'.join(said + (['Changed while that ran, and you had read them: %s.' % ', '.join(ran[:TOLD])] if ran else []))


def run():
    if os.environ.get('MAKOTO_HOLD'):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import makoto2
        return makoto2.run()
    try:
        event = json.load(sys.stdin)
        said = note(event, os.path.expanduser(os.environ.get('MAKOTO_STATE_DIR', '~/.claude/makoto_state')))
    except Exception:  # a notice that can't be worked out is not worth a word
        said = ''
    if said:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': event['hook_event_name'], 'additionalContext': said}}))
    return 0


if __name__ == '__main__':
    sys.exit(run())
