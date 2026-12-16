import os
import time
from pathlib import Path

import jwt
import requests
from dotenv import load_dotenv

load_dotenv()

APP_ID = os.environ["ENABLE_BANKING_APP_ID"]
KEY_PATH = os.environ["ENABLE_BANKING_KEY"]

BASE_URL = "https://api.enablebanking.com"


def get_headers():
    private_key = Path(KEY_PATH).read_text()
    now = int(time.time())

    token = jwt.encode(
        {
            "iss": "enablebanking.com",
            "aud": "api.enablebanking.com",
            "iat": now,
            "exp": now + 3600,
        },
        private_key,
        algorithm="RS256",
        headers={
            "kid": APP_ID,
            "typ": "JWT",
        },
    )

    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


def api_request(method, path, **kwargs):
    response = requests.request(
        method, f"{BASE_URL}{path}", headers=get_headers(), timeout=30, **kwargs
    )
    response.raise_for_status()
    return response.json()
