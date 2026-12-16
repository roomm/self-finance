import json
import os
from pathlib import Path

from bank_poc.poc.bank_api import api_request

DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))


def get_transactions(account_id, date_from=None, date_to=None):
    transactions = []
    params = {}

    if date_from:
        params["date_from"] = date_from

    if date_to:
        params["date_to"] = date_to
    else:
        params["strategy"] = "longest"

    page = 1

    while True:
        try:
            response = api_request(
                "GET", f"/accounts/{account_id}/transactions", params=params
            )

            batch = response["transactions"]
            transactions.extend(batch)

            print(
                f"Página {page}: {len(batch)} movimientos. Total: {len(transactions)}"
            )

            continuation = response.get("continuation_key")

            if not continuation:
                break

            params["continuation_key"] = continuation
            page += 1
        except Exception as e:
            print(f"Error en la página {page}: {e}")
            break

    return transactions


if __name__ == "__main__":
    session = json.loads((DATA_DIR / "session.json").read_text(encoding="utf-8"))

    # Seleccionar la primera cuenta
    account_id = session["accounts"][2]["uid"]

    # Descargar todo el histórico disponible
    transactions = get_transactions(account_id)

    # Guardar los datos originales
    (DATA_DIR / "transactions.json").write_text(
        json.dumps(transactions, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"\nTotal descargado: {len(transactions)} movimientos")

    print(f"Guardado en {DATA_DIR / 'transactions.json'}")
