"""Runs the app on a normal server with SQLite: uvicorn local:app --app-dir src"""
import os

from ndr.api import Settings, create_app
from ndr.store import SqliteDB

settings = Settings(db=SqliteDB(os.environ.get("DB_PATH", "local.db")), eval_enabled=os.environ.get("EVAL_ENABLED") == "true",
                    sarvam_key=os.environ.get("SARVAM_API_KEY", ""))
app = create_app(lambda request: settings)
