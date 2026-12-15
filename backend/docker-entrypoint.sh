#!/bin/sh
set -eu
python db_migrate.py
exec uvicorn main:app --host 0.0.0.0 --port 8000 "$@"