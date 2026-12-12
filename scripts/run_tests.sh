#!/bin/sh
# Run every tests/test_*.py (stdlib unittest, no hardware needed).
cd "$(dirname "$0")/.." || exit 1
exec python3 -m unittest discover -s tests -t . -v
