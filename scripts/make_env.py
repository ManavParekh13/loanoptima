"""Create .env from .env.example, filling every CHANGE_ME with a fresh random secret."""

import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src, dst = root / ".env.example", root / ".env"
if dst.exists():
    raise SystemExit(".env already exists - refusing to overwrite")
db_pw = secrets.token_urlsafe(24)
text = src.read_text()
text = text.replace("POSTGRES_PASSWORD=CHANGE_ME", f"POSTGRES_PASSWORD={db_pw}")
text = text.replace("loanoptima:CHANGE_ME@", f"loanoptima:{db_pw}@")
text = text.replace("JWT_SECRET=CHANGE_ME", f"JWT_SECRET={secrets.token_urlsafe(64)}")
unfilled = [ln for ln in text.splitlines() if not ln.startswith("#") and "CHANGE_ME" in ln]
if unfilled:
    raise SystemExit(f"unfilled placeholders: {unfilled}")
dst.write_text(text)
print("wrote .env with generated secrets")
