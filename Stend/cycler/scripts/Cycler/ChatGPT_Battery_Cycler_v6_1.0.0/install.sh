#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
"$PYTHON" -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ required"'
"$PYTHON" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
if [ -f dist/battery_cycler-1.0.0-py3-none-any.whl ]; then
  .venv/bin/python -m pip install --no-deps dist/battery_cycler-1.0.0-py3-none-any.whl
else
  .venv/bin/python -m pip install --no-deps .
fi
echo "Installed. Edit config.json: set the real serial port and replace BOTH example passwords, then run ./run.sh."
