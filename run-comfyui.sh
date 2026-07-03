#!/usr/bin/env bash
# One-click launcher for local ComfyUI (CPU torch build in venv)
cd "$(dirname "$0")/ComfyUI" || exit 1
exec ./venv/Scripts/python.exe main.py --cpu "$@"
