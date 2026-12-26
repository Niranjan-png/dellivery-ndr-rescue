"""Minimal async HTTP for the TMS and the LLM. Tests replace it with a fake."""
import json

import httpx


class NetworkError(Exception):
    """No usable response: the server may or may not have acted on the request."""


async def request(method, url, headers=None, body=None, timeout=10.0):
    """Returns (status, headers with lowercase names, text)."""
    data = None if body is None else json.dumps(body, ensure_ascii=False)
    headers = {"Content-Type": "application/json", **(headers or {})}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.request(method, url, headers=headers, content=data)
            return r.status_code, dict(r.headers), r.text
    except Exception as e:
        raise NetworkError(type(e).__name__) from e


async def upload(url, headers, fields, content, content_type, timeout=20.0):
    """Sends one file as a form. Returns (status, text)."""
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(url, headers=headers, data=fields, files={"file": ("speech", content, content_type)})
            return r.status_code, r.text
    except Exception as e:
        raise NetworkError(type(e).__name__) from e
