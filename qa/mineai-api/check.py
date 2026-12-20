"""Single authorized OpenAI-compatible connectivity check. No body or endpoint logging."""
import http.client
import json
import os
import re
import sys
from urllib.parse import urlsplit

LIMIT = 65536
EXPECTED = "CANARY_OK"


def endpoint(base):
    u = urlsplit(base.strip())
    if (u.scheme != "https" or u.username or u.password or u.query or u.fragment
        or u.port not in (None, 443)
        or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*", u.hostname or "")
        or not re.fullmatch(r"/[a-zA-Z0-9_./~-]*", u.path or "/")
        or any(p in (".", "..") for p in u.path.split("/"))):
        raise ValueError("invalid_endpoint")
    path = u.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return u.hostname, path


def probe(base, model, key, connection=http.client.HTTPSConnection):
    if not base or not model or not key:
        return "missing_config"
    if not re.fullmatch(r"[\x21-\x7e]{6,1024}", key) or not re.fullmatch(r"[a-zA-Z0-9][A-Za-z0-9._:/@-]{0,119}", model):
        return "invalid_model_or_key_format"
    try:
        host, path = endpoint(base)
    except ValueError:
        return "invalid_endpoint"
    try:
        c = connection(host, 443, timeout=25)
        try:
            c.request("POST", path, json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": "Reply with exactly CANARY_OK. Do not add explanation."}],
                "max_tokens": 128,
                "stream": False,
            }), {"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "User-Agent": "CraftAI-Model-Availability-Check/1.0"})
            response = c.getresponse()
            if response.status != 200:
                return "http_" + str(response.status)
            raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                return "oversized_response"
            result = json.loads(raw)
            message = result["choices"][0]["message"]["content"]
            return "response_verified" if isinstance(message, str) and message.strip() == EXPECTED else "response_marker_missing"
        finally:
            c.close()
    except (OSError, http.client.HTTPException):
        return "transport_failed"
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):
        return "unexpected_response_format"


def self_test():
    calls = []
    class Fake:
        status = 200
        def __init__(self, host, port, timeout):
            calls.append((host, port, timeout))
        def request(self, method, path, data, headers):
            assert method == "POST" and path == "/v1/chat/completions"
            assert headers["Authorization"] == "Bearer dummy-test-only"
            body = json.loads(data)
            assert body["model"] == "test-model" and body["max_tokens"] == 128 and not body["stream"]
        def getresponse(self):
            return self
        def read(self, _):
            return b'{"choices":[{"message":{"content":"CANARY_OK"}}]}'
        def close(self):
            pass

    assert probe("https://api.example.com/v1", "test-model", "dummy-test-only", Fake) == "response_verified"
    Fake.status = 307
    assert probe("https://api.example.com/v1", "test-model", "dummy-test-only", Fake) == "http_307"
    assert len(calls) == 2
    for bad in ["http://api.example.com/v1", "https://secret@api.example.com/v1",
                "https://api.example.com/v1?key=not-a-real-secret", "https://127.0.0.1/v1"]:
        assert probe(bad, "test-model", "dummy-test-only", Fake) == "invalid_endpoint"
    assert probe("https://api.example.com/v1", "test-model", "", Fake) == "missing_config"
    assert len(calls) == 2
    print("PASS dummy-only wiring, no-follow redirect, invalid endpoint and missing config")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    else:
        route = os.getenv("CHECK_ROUTE")
        if route not in {"primary", "backup"}:
            raise SystemExit("invalid_route")
        status = probe(os.getenv("CHECK_URL"), os.getenv("CHECK_MODEL"), os.getenv("CHECK_KEY"))
        print(json.dumps({"route": route, "requests_policy": "at_most_one", "result": status}))
        raise SystemExit(0 if status == "response_verified" else 1)
