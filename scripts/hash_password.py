"""Usage: python scripts/hash_password.py  -> prints OWNER_PASSWORD_HASH line for .env"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.auth import hash_password  # noqa: E402

pw = getpass.getpass("Owner password (min 12 chars): ")
if len(pw) < 12:
    sys.exit("Too short.")
if pw != getpass.getpass("Repeat: "):
    sys.exit("Mismatch.")
print("\nCopy this whole line into .env (replace the empty OWNER_PASSWORD_HASH= line):\n")
print("OWNER_PASSWORD_HASH='" + hash_password(pw) + "'")
