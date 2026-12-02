#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

# Arch and friends block system-wide pip installs, so use a venv
if [ ! -d .venv ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi
source .venv/bin/activate

python -m pip install -q -r requirements.txt
python main.py
