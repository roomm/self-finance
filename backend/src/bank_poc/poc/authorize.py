import json
import os
import uuid
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bank_poc.poc.bank_api import api_request

DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))

# 1. Buscar Banco Sabadell
banks = api_request("GET", "/aspsps", params={"country": "ES"})["aspsps"]

matches = [bank for bank in banks if "sabadell" in bank["name"].lower()]

if not matches:
    raise RuntimeError("No se ha encontrado Sabadell")

for i, bank in enumerate(matches):
    print(f"{i}: {bank['name']}")

bank = matches[int(input("Selecciona el banco: "))]

# 2. Calcular la duración del consentimiento
max_seconds = bank.get("maximum_consent_validity")

seconds = min(int(max_seconds or 864000), 180 * 86400) - 60

valid_until = (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()

# 3. Solicitar autorización
state = str(uuid.uuid4())

body = {
    "access": {"valid_until": valid_until},
    "aspsp": {"name": bank["name"], "country": "ES"},
    "state": state,
    "redirect_url": os.environ["ENABLE_BANKING_REDIRECT_URL"],
    "psu_type": "personal",
    "language": "es",
}

auth = api_request("POST", "/auth", json=body)

# 4. Abrir el navegador
print("\nAbriendo autorización bancaria...")
webbrowser.open(auth["url"])

print("\nCompleta la autorización en Sabadell.")
print("Copia la URL final de redirección.")

redirect = input("\nURL completa: ").strip()

params = parse_qs(urlparse(redirect).query)

if "error" in params:
    raise RuntimeError(params["error"])

if params.get("state", [None])[0] != state:
    raise RuntimeError("El state no coincide")

code = params["code"][0]

# 5. Crear sesión bancaria
session = api_request("POST", "/sessions", json={"code": code})

# 6. Guardar la sesión localmente
DATA_DIR.mkdir(parents=True, exist_ok=True)
(DATA_DIR / "session.json").write_text(json.dumps(session, indent=2), encoding="utf-8")

print("\nSesión creada correctamente.")
print("Cuentas disponibles:")

for i, account in enumerate(session["accounts"]):
    print(f"{i}: {account['uid']}")

print("\nAutorización solicitada hasta:", valid_until)
