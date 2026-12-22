"""Creates backend/.env from .env.example, or adds settings that a newer version needs.
Fills in the two generated secrets. Never prints them, and never overwrites a value you set."""
import re
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

here = Path(__file__).resolve().parent.parent
env, example = here / ".env", here / ".env.example"
text = env.read_text(encoding="utf-8") if env.exists() else ""
created = not text
for line in example.read_text(encoding="utf-8").splitlines():
    m = re.match(r"^([A-Z_]+)=", line)
    if m and not re.search(rf"(?m)^{m.group(1)}=", text):
        text += ("" if text.endswith("\n") or not text else "\n") + line + "\n"
generated = {"JWT_SECRET": lambda: secrets.token_urlsafe(48), "TOKEN_ENCRYPTION_KEY": lambda: Fernet.generate_key().decode(),
             "N8N_SECRET": lambda: secrets.token_urlsafe(32), "N8N_INTAKE_KEY": lambda: secrets.token_urlsafe(32)}
for key, make in generated.items():
    if re.search(rf"(?m)^{key}=\s*$", text):
        text = re.sub(rf"(?m)^{key}=\s*$", f"{key}={make()}", text)
env.write_text(text, encoding="utf-8")
print("Created backend/.env" if created else "Updated backend/.env (your existing values were kept)")
