"""Extract an encrypted ColdReach snapshot without replacing the running database."""
import argparse
import os
from pathlib import Path
import sqlite3
from cryptography.fernet import Fernet
os.environ['COLDREACH_LOCAL']='1'
from app.core.config import settings


def restore(source, output):
    data=Fernet(settings.ENCRYPTION_KEY).decrypt(Path(source).read_bytes())
    if not data.startswith(b"SQLite format 3"):
        raise ValueError("Invalid snapshot")
    with open(output,'xb') as stream:
        stream.write(data)
    with sqlite3.connect(output) as db:
        if db.execute("pragma integrity_check").fetchone()[0]!="ok":
            raise RuntimeError("Invalid database")
    print("Verified extracted database",output)


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument("snapshot")
    parser.add_argument("destination")
    args=parser.parse_args()
    restore(args.snapshot,args.destination)
