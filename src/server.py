"""Starts the app: uvicorn server:app --app-dir src
With DB_URL set it uses Cloudflare D1 through the Worker; without it, a local SQLite file."""
import os

from ndr.api import Settings, create_app
from ndr.store import GatewayDB, SqliteDB
from ndr.tms import BASE_URL


def env(name, default=""):
    return os.environ.get(name, default).strip()  # a line break pasted into a dashboard breaks HTTP headers


db = GatewayDB(env("DB_URL"), env("GATEWAY_SECRET", "")) if env("DB_URL") else SqliteDB(env("DB_PATH", "local.db"))
settings = Settings(db=db, eval_enabled=env("EVAL_ENABLED") == "true", sarvam_key=env("SARVAM_API_KEY", ""),
                    tms_url=env("TMS_URL") or BASE_URL, tms_key=env("TMS_API_KEY"), secret=env("GATEWAY_SECRET"),
                    ops_user=env("OPS_USER", "ops"), ops_password=env("OPS_PASSWORD"),
                    remind_minutes=int(env("REMIND_MINUTES", "60")), contact_limit=int(env("CONTACT_LIMIT", "200")))
app = create_app(lambda request: settings)
