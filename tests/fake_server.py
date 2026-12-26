"""The fake TMS over HTTP, for testing the real Workers build: python tests/fake_server.py (port 8799)."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent / "src")]
import uvicorn  # noqa: E402
from fake_tms import FakeTms  # noqa: E402
from fastapi import FastAPI, Request, Response  # noqa: E402

from ndr.http import NetworkError  # noqa: E402

app, fake = FastAPI(), FakeTms(fail=0.1, lose=0.3)
for i, reason in enumerate(["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED"] * 5):
    fake.add(f"DLV{i}", reason)


@app.api_route("/{path:path}", methods=["GET", "POST"])
async def any_route(path: str, request: Request):
    raw = await request.body()
    url = "x.net/" + path + ("?" + request.url.query if request.url.query else "")
    try:
        status, _, text = await fake.send(request.method, url, dict((k.title(), v) for k, v in request.headers.items()), json.loads(raw) if raw else None)
    except NetworkError:
        status, text = 500, "lost"  # the write happened, but the caller sees an error
    return Response(text, status, media_type="application/json")

if __name__ == "__main__":
    uvicorn.run(app, port=8799, log_level="warning")
