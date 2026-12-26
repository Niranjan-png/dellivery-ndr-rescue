"""Minimal async HTTP. Uses fetch inside Cloudflare Workers and httpx elsewhere."""
import asyncio
import json


class NetworkError(Exception):
    """No usable response: the server may or may not have acted on the request."""


async def request(method, url, headers=None, body=None, timeout=10.0):
    """Returns (status, headers with lowercase names, text)."""
    data = None if body is None else json.dumps(body, ensure_ascii=False)
    headers = {"Content-Type": "application/json", **(headers or {})}
    try:
        from workers import fetch
    except ImportError:
        fetch = None
    try:
        if fetch:
            opts = {"method": method, "headers": headers}
            if data is not None:
                opts["body"] = data

            async def go():
                r = await fetch(url, **opts)
                return r.status, {"retry-after": r.headers.get("retry-after")}, await r.text()
            return await asyncio.wait_for(go(), timeout)
        import httpx
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.request(method, url, headers=headers, content=data)
            return r.status_code, dict(r.headers), r.text
    except Exception as e:
        raise NetworkError(type(e).__name__) from e
