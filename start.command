#!/bin/zsh
set -eu
cd "${0:A:h}"
if [[ -x .venv/bin/python ]]; then
  .venv/bin/python app.py
elif [[ -x ../.venv/bin/python ]]; then
  ../.venv/bin/python app.py
else
  print -u2 'Create a Python environment first; see README.md → Fresh checkout setup.'
  exit 1
fi
