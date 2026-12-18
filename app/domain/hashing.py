import hashlib
import json


def content_hash(obj) -> str:
    """Stable hash of a JSON-able object (key order and whitespace independent)."""
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()
