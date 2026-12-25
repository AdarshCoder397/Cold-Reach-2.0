#!/bin/bash
set -eu
cd "$(dirname "$0")"
umask 077
export LIVE_SEND=false PILOT_RECIPIENT=""
case "${1:-preview}" in
  preview) ;;
  pilot)
    read -r -p "Enter the one test recipient you control: " PILOT_RECIPIENT
    [[ "$PILOT_RECIPIENT" =~ ^[^[:space:]@,]+@[^[:space:]@,]+[.][^[:space:]@,]+$ ]] || exit 1
    export LIVE_SEND=true PILOT_RECIPIENT
    ;;
  live)
    echo "Active campaigns can deliver real email immediately. Review the queue first."
    read -r -p "Type LIVE to start delivery: " answer
    [[ "$answer" == LIVE ]] || exit 1
    export LIVE_SEND=true
    ;;
  demo) export COLDREACH_DEMO=1 ;;
  *) echo "Choose preview, pilot, live or demo."; exit 1 ;;
esac
  if ! backend/venv/bin/python -c 'import fastapi, celery, pandas, cryptography, sqlalchemy, uvicorn, passlib, jose, httpx, pydantic_settings, openpyxl, bcrypt, multipart, email_validator' 2>/dev/null; then
    python3.11 -m venv backend/venv
    backend/venv/bin/python -m pip install -r backend/requirements.txt
  fi
backend/venv/bin/python backend/setup_local.py
if [ ! -f frontend/dist/index.html ] || [ -n "$(find frontend/src -type f -newer frontend/dist/index.html -print -quit)" ]; then
  (cd frontend && (npm run build || (npm ci && npm run build)))
fi
cd backend
if [ -n "${COLDREACH_DEMO:-}" ]; then exec venv/bin/python demo.py; fi
exec venv/bin/python local.py
