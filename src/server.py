"""Starts the app: uvicorn server:app --app-dir src
With DB_URL set it uses Cloudflare D1 through the Worker; without it, a local SQLite file."""
import os

from ndr.api import Settings, create_app
from ndr.store import GatewayDB, SqliteDB
from ndr.tms import BASE_URL

env = os.environ.get
db = GatewayDB(env("DB_URL"), env("GATEWAY_SECRET", "")) if env("DB_URL") else SqliteDB(env("DB_PATH", "local.db"))
settings = Settings(db=db, eval_enabled=env("EVAL_ENABLED") == "true", sarvam_key=env("SARVAM_API_KEY", ""),
                    tms_url=env("TMS_URL") or BASE_URL)
app = create_app(lambda request: settings)
