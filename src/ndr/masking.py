"""Removes personal details before text goes to an LLM or a log."""
import re

EMAIL = re.compile(r"\S+@\S+")
LONG_NUMBER = re.compile(r"\+?\d(?:[\s-]?\d){4,}")  # phones, pincodes, order numbers
# A comma/sentence chunk that looks like part of an address is hidden completely.
ADDRESS_WORDS = re.compile(
    r"\b(flat|house|plot|sector|street|road|lane|nagar|colony|apartments?|floor|block|cross|society|building|"
    r"tower|villa|makaan|makan|gali|mohalla|door no|near|landmark|opposite|behind|ke paas)\b"
    r"|के पास|मकान|गली|नगर|मोहल्ला|फ्लैट|அருகில்|தெரு|நகர்|வீட்டு எண்", re.I)


def mask(text, customer=None):
    text = EMAIL.sub("[EMAIL]", text)
    text = LONG_NUMBER.sub("[NUMBER]", text)
    customer = customer or {}
    private = [customer.get("name") or "", *(customer.get("name") or "").split()]
    address = customer.get("address") or {}
    private += [address.get("line1") or "", address.get("landmark") or ""]
    for value in sorted((p for p in private if len(p) > 2), key=len, reverse=True):
        text = re.sub(re.escape(value), "[PRIVATE]", text, flags=re.I)
    chunks = re.split(r"([,;.\n।])", text)
    return "".join("[ADDRESS]" if ADDRESS_WORDS.search(c) else c for c in chunks)
