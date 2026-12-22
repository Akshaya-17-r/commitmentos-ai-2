"""TEST ONLY: runs the API on an in-memory mongomock database, for checking the UI without MongoDB.
Nothing is saved. Never use this for real work: run `uvicorn app.main:app` with MONGODB_URI instead."""
import os

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-for-real-use-0123456789")
import mongomock  # noqa: E402
import uvicorn  # noqa: E402

from app import db  # noqa: E402

db.connect(mongomock.MongoClient(tz_aware=True))
from app.main import app  # noqa: E402

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
