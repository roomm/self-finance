from fastapi import FastAPI, Response, status

from bank_poc import db

app = FastAPI(title="Personal Finance API")


@app.get("/api/health")
def health(response: Response) -> dict[str, str]:
    database_ok = db.check_database()
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if database_ok else "degraded",
        "database": "ok" if database_ok else "unavailable",
    }
