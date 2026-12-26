"""Cloudflare Workers entry point."""
from workers import asgi

from ndr.api import Settings, create_app
from ndr.store import D1DB
from ndr.tms import BASE_URL


def from_env(request):
    env = request.scope["env"]
    return Settings(db=D1DB(env.DB), eval_enabled=str(getattr(env, "EVAL_ENABLED", "")) == "true",
                    sarvam_key=str(getattr(env, "SARVAM_API_KEY", None) or ""),
                    tms_url=str(getattr(env, "TMS_URL", None) or BASE_URL))


Default = asgi.entrypoint(create_app(from_env))
