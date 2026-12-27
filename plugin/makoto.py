"""Makoto: says when a file changed since the session read it, with the lines that no longer hold; when the session wrote down a web
address that stood in nothing it was shown; and when it ends on work it names as still to do, after its chat was shortened. Otherwise it
says nothing.

One hook event on stdin; at most one note on stdout. Kept for each session (and each helper in it): one small file for each file
read, holding the lines that were shown and the file's modified time then. A file whose time moved is compared: lines that were shown
and are gone are told once, unless the call that just ran is the one that changed them.
"""
import hashlib
import json
import os
import re
import sys
import time
import zlib

MOST = 262144  # bytes of a file or an output looked at
TOLD = 10      # changed lines one note shows; past that it only names the file
WIDE = 400     # characters of a line shown
EDITS = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
ADDRESS = re.compile(r'https?://[\w-]+(?:\.[\w-]+)+(?::\d+)?/[^\s<>"\'`)\]}|\\,;]+')  # with a path: a bare site is known or not
MADE_UP = re.compile(r'//(?:[\d.]+|[^/]*\bexample\.\w+|[^/]*\.(?:test|invalid|example|local|localhost))[:/]|[{$%]')  # meant as examples
CODE = re.compile(r'(?s)```.*?(?:```|\Z)|(?m:^\s*(?:>|\|).*$)')  # shown, not said: code, quotes, tables
OPEN = re.compile(r"(?i)[^\w`]*(?:next(?: up)?(?:,| is| are|:| comes)|(?:the )?next step is|still to do|remaining work"
                  r"|(?:(?:now|then|first),? )?(?:I'll|I will|I'm going to|let me(?! know))\b)")
THEIRS = re.compile(r'(?i)\b(?:if|once|unless|until|you|your|wait\w*|background|tell|pick|choose|leave|keep)\b')  # the user's turn, something still runs, or no step
LOOK = ('Edit', 'MultiEdit', 'Read', 'Grep', 'Glob')  # these change nothing, or only a part they give


def strings(value):
    if isinstance(value, dict):
        value = list(value.values())
    return [t for v in value for t in strings(v)] if isinstance(value, list) else [value] if isinstance(value, str) else []


def body(path, most=MOST):
    """The file's text; None where there is no such text file."""
    try:
        with open(path, 'rb') as stream:
            data = stream.read(most)
    except OSError:
        return None
    return None if b'\0' in data else data.decode('utf-8', 'replace')


def lines(text):
    """Its lines that say something; None for None."""
    return None if text is None else [t for t in (x.strip() for x in text.splitlines()) if len(t) > 3]


def before(text, given):
    """The lines TEXT held before the edit GIVEN: what it put in is put back as it was, at each place where it may have been put."""
    old, new, at, held = str(given.get('old_string') or ''), str(given.get('new_string') or ''), -1, set()
    for _ in range(20 if new else 0):
        at = text.find(new, at + 1)
        if at < 0:
            break
        held.update(lines(text[:at] + old + text[at + len(new):]))
    return held | set(lines(text.replace(new, old))) if held else held


def moved(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def keep(folder, path, shown, stamp, held=()):
    """What the session was shown of a file, and a mark of each other line HELD by it then: so a line is called new only where it is."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    place = os.path.join(folder, hashlib.sha256(path.encode()).hexdigest()[:32])
    with open('%s.%d' % (place, os.getpid()), 'w', encoding='utf-8') as stream:
        json.dump([path, stamp, shown, sorted({zlib.crc32(x.encode()) for x in held} - {zlib.crc32(x.encode()) for x in shown})], stream)
    os.replace(stream.name, place)


def change(gone, now, known, rest):
    """Each line that is gone, with the line new since then that is most like it, if there is one."""
    from difflib import get_close_matches
    new = [x for x in dict.fromkeys(now) if x not in known and zlib.crc32(x.encode()) not in rest]
    return [(line, *get_close_matches(line, new, 1)) for line in gone]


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


def cut(path):
    """Whether the chat was shortened since anyone, the user or this notice, last spoke to it."""
    short = False
    with open(path, encoding='utf-8') as rows:
        for row in rows:
            if 'compact_boundary' in row or 'hook_additional_context' in row or '"user"' in row:
                row = json.loads(row)
                given, told = (row.get('message') or {}).get('content'), row.get('attachment') or {}
                asked = row.get('type') == 'user' and not row.get('isCompactSummary') and 'tool_result' not in str(given)[:200]
                if row.get('subtype') == 'compact_boundary':
                    short = True
                elif asked or told.get('type') == 'hook_additional_context' and told.get('hookEvent') == 'Stop':
                    short = False
    return short


def undone(event):
    """The end of the answer from where it names work still to do: said and stopped, in a chat that was shortened on the way."""
    last = [t for t in re.split(r'(?<=[.!?:])\s+|\n+', CODE.sub(' ', event.get('last_assistant_message') or '')) if re.search(r'\w', t)][-5:]
    for at, part in enumerate(last if not any('?' in t for t in last) else ()):
        if OPEN.match(part) and not THEIRS.search(' '.join(last[at:])):
            return '' if event.get('background_tasks') or not cut(event['transcript_path']) else (
                'You stopped with this undone: "%s" The chat was shortened since the request. Go on if the request covers it.' % ' '.join(last[at:])[:WIDE])
    return ''


def note(event, state):
    if event.get('hook_event_name') == 'Stop':
        return undone(event)
    tool, cwd = event.get('tool_name'), event.get('cwd') or os.getcwd()
    given = '\n'.join(strings(event.get('tool_input')))
    began = time.time_ns() - int((event.get('duration_ms') or 0) + 100) * 1000000
    folder = os.path.join(state, hashlib.sha256(('%s %s' % (event.get('session_id'), event.get('agent_id'))).encode()).hexdigest()[:32])
    for old in os.scandir(state) if not tool and os.path.isdir(state) else ():  # with a message: folders no session used for a month go
        if re.fullmatch('[0-9a-f]{32}', old.name) and old.stat().st_mtime < time.time() - 30 * 86400:
            import shutil  # only here: a tenth of a call's time
            shutil.rmtree(old.path, ignore_errors=True)
    answer = '' if tool in EDITS else '\n'.join(
        strings(event.get('tool_response') or event.get('error')))[:MOST]
    if isinstance(event.get('tool_response'), dict) and event['tool_response'].get('persistedOutputPath'):
        answer = answer[:2000]  # too long an output: Claude is shown its start and where the rest was put
    seen = {x.strip() for text in (given, answer) for x in text.splitlines()}
    seen |= {re.sub(r'^(\S*?[:-])?\d+[:\t-]', '', x).strip() for x in seen}
    whole = strings(event.get('tool_input'))
    exact = [w for w in whole if tool != 'Bash' and len(w) < 1024 and '\0' not in w]  # a prompt that speaks of a file changes none
    word = re.compile(r'[\w.~/@+-]*\w')
    whole += [a or b for a, b in re.findall(r'"([^"\n]+)"|\'([^\'\n]+)\'', given)]  # a path may hold a space
    asked = {os.path.expanduser(w) for w in word.findall(given) + [w for w in whole if len(w) < 1024 and '\0' not in w]} if tool else set()
    places = [cwd] + [p for p in (os.path.join(cwd, w) for w in asked) if os.path.isdir(p)]
    leads = {w: {os.path.normpath(os.path.join(p, w)) for p in places} for w in exact or asked}
    meant = set().union(*leads.values())  # the files and folders the call names
    lost = {os.path.basename(w) for w, to in leads.items() if tool == 'Bash' and not any(map(os.path.exists, to))}  # a command may name one from a folder of its own
    part = tool == 'Read' and ('offset' in event['tool_input'] or 'limit' in event['tool_input'])
    kept, said, ran, room = {}, [], [], TOLD
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as stream:
                path, stamp, shown, rest = json.load(stream)
        except (OSError, ValueError):
            continue
        at = moved(path)
        if at != stamp:
            text = body(path, 16 * MOST)  # what was shown may stand further down now
            now, still = lines(text), set(lines(text) or ())
            here = os.path.relpath(path, cwd) if path.startswith(cwd + os.sep) else path
            during = at >= began
            named = path in meant or os.path.basename(path) in lost or not at and any(path.startswith(m + os.sep) for m in meant)
            own = before(text, event['tool_input']) if tool == 'Edit' and named and text else set()
            cut = [x.strip() for x in given.splitlines()] if tool in ('Edit', 'MultiEdit') and named and not own else []  # the edit left nothing to undo
            gone = [x for x in shown if x not in still | own and not any(c and c in x for c in cut)]
            told = change(gone, lines(body(path)) or (), set(shown), set(rest)) if gone and now is not None and len(gone) <= room else []
            if part and named:  # it has just seen this part as it is now
                gone = [x for x, *new in told if not set(new) & seen] if told else gone
                told = [x for x in told if x[0] in gone]
            if not gone or named and (tool == 'Write' or tool == 'Read' and not part or tool not in LOOK and (during or not at or not event.get('duration_ms'))):
                told = []  # nothing it was shown is gone, or this call is the one that read or changed it
            elif not at:
                said.append('%s is gone since you read it.' % here)
            elif during and tool == 'Bash':
                ran.append(here)
                told = []
            else:
                said.append('%s changed since you read it:%s' % (here, ''.join('\n%s %s' % (sign, x[:WIDE]) for pair in told for sign, x in zip('-+', pair)) or ' read it again.'))
                room -= len(gone)
            shown = [x for x in shown if x in still] + [x for _, *new in told for x in new]  # the note showed the new line
            keep(folder, path, shown, at, now or ())
        kept[path] = shown
    names = asked | {w for w in word.findall(answer) if tool and ('/' in w or '.' in w)}
    for path in {os.path.normpath(os.path.join(p, w)) for w in names for p in places}:
        if os.path.isfile(path):
            stamp, shown = moved(path), kept.get(path, [])
            had = set(shown)
            held = lines(body(path)) or ()
            fresh = [x for x in dict.fromkeys(held) if x in seen and x not in had]
            if fresh:
                keep(folder, path, shown + fresh, stamp, held)
    try:
        made = unsourced(event)
    except (OSError, ValueError, KeyError):
        made = []
    if made:
        said.append('In nothing you were shown, so maybe made up: %s. Open it or take it out.' % ', '.join(made[:TOLD]))
    return '\n'.join(said + (['Changed while that ran, and you had read them: %s.' % ', '.join(ran[:TOLD])] if ran else []))


def run():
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
