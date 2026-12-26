"""Client for Dellivery's TMS: rate limit, retries with backoff, pagination, idempotent writes."""
import asyncio
import hashlib
import json
import random
import time

from . import http

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
LIMIT, WINDOW = 28, 60.0  # the TMS allows 30 a minute; we keep 2 spare
ATTEMPTS = 7


class TmsRejected(Exception):
    """The TMS understood the request and said no (4xx). Retrying will not help."""
    def __init__(self, status, code, message):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code = status, code


class TmsUnavailable(Exception):
    """Every attempt failed. For a write, the outcome is unknown until checked."""


def tenant_id(key):
    """Identifies an API key in our tables without exposing it."""
    return hashlib.sha256(key.encode()).hexdigest()[:16]


class Tms:
    def __init__(self, key, db, base=BASE_URL, send=http.request, sleep=asyncio.sleep, budget=None):
        """budget: total seconds this client may spend, counted from its first call. None means no limit."""
        self.budget, self.deadline = budget, None
        self.key, self.db, self.base, self.send, self.sleep = key, db, base, send, sleep
        self.tenant = tenant_id(key)

    async def _pause(self, seconds):
        """Waits, or gives up at once if the wait would go past the budget."""
        if self.deadline and time.monotonic() + seconds > self.deadline:
            raise TmsUnavailable(f"a wait of {seconds:.0f}s does not fit the time budget")
        await self.sleep(seconds)

    async def _wait_for_slot(self):
        """Rate limit shared by all requests using this key, because it lives in the database."""
        while True:
            t = time.time()
            # Counting and inserting in one statement means two requests cannot both take the last slot.
            took = await self.db.run(
                "INSERT INTO tms_calls (tenant, at) SELECT ?, ? WHERE "
                "(SELECT COUNT(*) FROM tms_calls WHERE tenant = ? AND at > ?) < ?",
                self.tenant, t, self.tenant, t - WINDOW, LIMIT)
            if took:
                if random.random() < 0.05:
                    await self.db.run("DELETE FROM tms_calls WHERE at < ?", t - 10 * WINDOW)
                return
            rows = await self.db.all(
                "SELECT MIN(at) AS at FROM tms_calls WHERE tenant = ? AND at > ?", self.tenant, t - WINDOW)
            await self._pause(max(0.2, (rows[0]["at"] or t) + WINDOW - t + 0.05))

    async def call(self, method, path, body=None, idem_key=None):
        headers = {"Authorization": f"Bearer {self.key}"}
        if idem_key:
            headers["Idempotency-Key"] = idem_key  # the SAME key on every retry
        last = ""
        if self.budget and not self.deadline:
            self.deadline = time.monotonic() + self.budget
        for attempt in range(ATTEMPTS):
            await self._wait_for_slot()
            timeout = min(10.0, self.deadline - time.monotonic()) if self.deadline else 10.0
            if timeout <= 0:
                raise TmsUnavailable("time budget used up")
            wait = min(8.0, 0.4 * 2 ** attempt) * random.uniform(0.7, 1.3)
            try:
                status, h, text = await self.send(method, self.base + path, headers, body, timeout)
            except http.NetworkError as e:
                last = str(e)
            else:
                if status < 400:
                    try:
                        return json.loads(text)
                    except ValueError:
                        last = "unreadable response"
                elif status == 429:
                    last = "429"
                    try:
                        wait = float(h.get("retry-after") or wait) + 0.2
                    except ValueError:
                        pass
                elif status >= 500:
                    last = str(status)
                else:
                    try:
                        err = json.loads(text)["error"]
                    except (ValueError, KeyError, TypeError):
                        err = {}
                    raise TmsRejected(status, err.get("code", "ERROR"), err.get("message", ""))
            if attempt < ATTEMPTS - 1:
                await self._pause(wait)
        raise TmsUnavailable(f"{method} failed {ATTEMPTS} times, last: {last}")

    # Reads
    async def ndr(self, awb):
        rows = (await self.call("GET", f"/v1/ndr?awb={awb}"))["data"]
        return rows[0] if rows else None

    async def ndr_page(self, page, status="open", per_page=50):
        return await self.call("GET", f"/v1/ndr?status={status}&page={page}&per_page={per_page}")

    async def all_ndrs(self, status="open"):
        page = 1
        while page:
            res = await self.ndr_page(page, status)
            for row in res["data"]:
                yield row
            page = res["next_page"]

    async def shipment(self, awb):
        return await self.call("GET", f"/v1/shipments/{awb}")

    async def pincode_ok(self, pincode):
        res = await self.call("GET", f"/v1/pincodes/{pincode}")
        return bool(res.get("valid") and res.get("serviceable"))

    # Writes
    async def write(self, awb, action, body, idem_key):
        """action is the last part of the URL: reattempt, address, payment-mode, rto or opt-out."""
        return await self.call("POST", f"/v1/shipments/{awb}/{action}", body, idem_key)


def already_applied(shipment, action, body):
    """Does the shipment already show this change? Used before a write and after a lost response."""
    if action == "reattempt":
        n = shipment.get("next_attempt") or {}
        return (shipment.get("status") == "REATTEMPT_SCHEDULED"
                and n.get("date") == body["date"] and n.get("slot") == body["slot"])
    if action == "address":
        a = shipment.get("address") or {}
        return all(a.get(k) == body[k] for k in ("line1", "landmark", "pincode"))
    if action == "payment-mode":
        return str(shipment.get("payment_mode", "")).startswith("PREPAID")
    if action == "rto":
        return str(shipment.get("status", "")).startswith("RTO")
    return bool(shipment.get("opted_out"))
