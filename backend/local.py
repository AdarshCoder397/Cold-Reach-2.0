"""Single-machine launcher. No Redis, Docker or external database required."""
import os
from pathlib import Path
import threading
import logging
import time
from contextlib import asynccontextmanager
from fastapi.staticfiles import StaticFiles
import uvicorn

root = Path(__file__).resolve().parents[1]
os.environ["COLDREACH_LOCAL"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///" + str(root / ".local" / "coldreach.sqlite")
from main import app
from app.core.config import settings
from app.services import sheets
from app.core.database import engine
from app.services.maintenance import snapshot, heartbeat
from datetime import datetime
from app.workers.tasks import send_due_emails, check_replies, run_daily_scheduler, process_campaign_changes


def loop(stop):
    next_check = 0
    last_check = 0
    def perform(label,job):
        try:
            job()
            heartbeat["errors"].pop(label,None)
        except Exception as error:
            heartbeat["errors"][label]=type(error).__name__
            logging.exception("%s failed",label)
    while not stop.is_set():
        if time.monotonic() >= next_check or time.time()-last_check > 260:
            perform("Inbox",check_replies.run)
            perform("Sheets",sheets.sync)
            perform("Settings",process_campaign_changes.run)
            perform("Scheduler",run_daily_scheduler.run)
            perform("Backup",lambda: snapshot(engine))
            last_check=time.time()
            next_check=time.monotonic()+240
        if settings.LIVE_SEND and not stop.is_set() and not any(
                k in heartbeat["errors"] for k in ("Inbox","Sheets","Settings","Scheduler")):
            perform("Delivery",send_due_emails.run)
        heartbeat["last"]=datetime.utcnow().isoformat()+"Z"
        stop.wait(30)


@asynccontextmanager
async def lifespan(_):
    stop = threading.Event()
    thread = threading.Thread(target=loop, args=(stop,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)


app.router.lifespan_context = lifespan
app.mount("/", StaticFiles(directory=root / "frontend" / "dist", html=True), name="ui")
if __name__ == "__main__":
    import socket
    mode = ("PILOT • " + settings.PILOT_RECIPIENT if settings.PILOT_RECIPIENT else "LIVE") if settings.LIVE_SEND else "PREVIEW • delivery off"
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 8000))
        print("ColdReach at http://localhost:8000 • " + mode)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8000, access_log=False))
        server.run(sockets=[sock])
