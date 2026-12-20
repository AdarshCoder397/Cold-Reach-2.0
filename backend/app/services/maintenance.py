"""Local worker heartbeat and consistent, encrypted SQLite snapshots."""
from datetime import datetime
import os, sqlite3, threading
from pathlib import Path
from cryptography.fernet import Fernet
from app.core.config import settings

heartbeat = dict(last=None,errors={},backup=None)
lock=threading.Lock()


def snapshot(engine,manual=False):
    with lock:
        path=Path(engine.url.database)
        folder=path.parent/'backups'
        folder.mkdir(mode=0o700,exist_ok=True)
        now=datetime.now()
        name=now.strftime("manual-%Y%m%d-%H%M%S-%f.enc" if manual else "daily-%Y%m%d.enc")
        dest=folder/name
        if not dest.exists():
            mem=sqlite3.connect(':memory:')
            try:
                with engine.connect() as conn:
                    conn.connection.driver_connection.backup(mem)
                if mem.execute("pragma quick_check").fetchone()[0]!="ok":
                    raise RuntimeError("Backup integrity check failed")
                data=Fernet(settings.ENCRYPTION_KEY).encrypt(mem.serialize())
            finally:
                mem.close()
            temp=dest.with_suffix(".tmp")
            temp.write_bytes(data)
            temp.chmod(0o600)
            os.replace(temp,dest)
            for old in sorted(folder.glob('daily-????????.enc'))[:-7]:
                old.unlink()
        heartbeat["backup"]=name
        return name
