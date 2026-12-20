#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ -x "$HOME/VAUDIO_V2/.venv/bin/python" ]; then P="$HOME/VAUDIO_V2/.venv/bin/python"; else P=python3; fi
if ! "$P" -c 'import numpy' 2>/dev/null; then
 python3 -m venv .venv || exit 1
 P=.venv/bin/python
 "$P" -m pip install -r requirements.txt || exit 1
fi
exec "$P" server.py
