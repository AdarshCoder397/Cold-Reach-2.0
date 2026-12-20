"""Initialize local credentials once without printing secrets or replacing existing keys."""
from pathlib import Path
import secrets, os
from cryptography.fernet import Fernet

root = Path(__file__).resolve().parents[1]
private = root / '.local'
private.mkdir(mode=0o700, exist_ok=True)
os.umask(0o077)
path = private / 'settings.env'
if not path.exists():
    with path.open('x') as f:
        print('SECRET_KEY=' + secrets.token_urlsafe(48), file=f)
        print('ENCRYPTION_KEY=' + Fernet.generate_key().decode(), file=f)
        print('POSTGRES_PASSWORD=' + secrets.token_hex(24), file=f)
        print('LIVE_SEND=false', file=f)
