#!/bin/sh
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
if [ ! -x .venv/bin/python ]; then
  echo "Please run install.sh in this folder first: sh install.sh"
  exit 1
fi
exec .venv/bin/python -m backend "$@"
