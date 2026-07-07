#!/usr/bin/env bash
# One-click launcher for the local Server (request router -> hython)
cd "$(dirname "$0")/Server" || exit 1
exec python server.py "$@"
