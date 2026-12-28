#!/bin/sh
# Mac and Linux. Needs internet once. Everything is installed inside this folder.
failed() {
  echo
  echo "FAILED - please check that Python 3.11 or newer is installed and the internet works."
  echo "On Ubuntu and Debian, this may also be needed: sudo apt install python3-venv"
  echo "If it still fails, copy the text above into an issue on GitHub."
  exit 1
}
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
if [ ! -x .venv/bin/python ]; then
  for name in python3 python3.14 python3.13 python3.12 python3.11; do
    if "$name" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      python=$name
      break
    fi
  done
  [ -n "$python" ] || failed
  # an unfinished .venv would be taken for a good one next time
  "$python" -m venv .venv || { rm -rf .venv; failed; }
fi
.venv/bin/python -m pip install -r requirements.txt || failed
node_dir=$(.venv/bin/python -c 'import pathlib, nodejs_wheel; print(pathlib.Path(nodejs_wheel.__file__).parent)') || failed
export PATH="$node_dir/bin:$PATH"
cd frontend || failed
node "$node_dir/lib/node_modules/npm/bin/npm-cli.js" ci --no-audit --no-fund || failed
node node_modules/vite/bin/vite.js build || failed
echo
echo OK
