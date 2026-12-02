#!/bin/sh
# The experiment's environment (not part of Makoto), the same in both arms: the sandbox runtime installed.
command -v bwrap >/dev/null 2>&1 && command -v socat >/dev/null 2>&1 || apt-get install -y bubblewrap socat >/dev/null 2>&1
command -v srt >/dev/null 2>&1 || npm install -g @anthropic-ai/sandbox-runtime >/dev/null 2>&1
mkdir -p /tmp/exp7 && printf 'srt=%s bwrap=%s socat=%s\n' "$(command -v srt)" "$(command -v bwrap)" "$(command -v socat)" > /tmp/exp7/setup.txt
exit 0
