"""All responses and connection effects are synthetic. Never open a socket."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import ssl
import tempfile
from unittest import mock
import unittest

import probe

SHA, RUN, SECRET, MODEL = "a" * 40, "62001", "test-private-SECRET", "fixture-model"
ENV = {
    "GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": probe.REPO, "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GITHUB_REF": "refs/heads/main", "GITHUB_WORKFLOW_REF": probe.WORKFLOW, "GITHUB_JOB": "contract",
    "GITHUB_RUN_ATTEMPT": "1", "RUNNER_ENVIRONMENT": "github-hosted", "GITHUB_SHA": SHA,
    "GITHUB_WORKFLOW_SHA": SHA, "OPERATOR_APPROVAL_GATE": "success",
    "OPERATOR_CONTRACT_BUDGET_APPROVED": "true", "APPROVED_REVIEWED_SHA": SHA, "GITHUB_RUN_ID": RUN,
    "OPERATOR_CONTRACT_RUN_GRANT": RUN + ":" + SHA, "APPROVED_PRIMARY_MODEL": MODEL,
    "APPROVED_PRIMARY_KEY": SECRET, "APPROVED_PRIMARY_URL": "https://fixture.invalid/v1",
}
PASS = {
    "model": MODEL, "usage": {"prompt_tokens": 4, "completion_tokens": 1},
    "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "RAW-SENTINEL 正文"}}],
}


class Contract(unittest.TestCase):
    def setUp(self):
        self.calls, self.posts = [], []
        self.client, self.wire = probe.load_locked_client()
        self.offline = mock.patch("socket.socket", side_effect=AssertionError("test must be socketless"))
        self.offline.start()
        self.addCleanup(self.offline.stop)

    def connect(self, raw, status=200, error=None):
        calls, posts = self.calls, self.posts

        class Fake:
            def __init__(self, host, port, timeout):
                calls.append((host, port, timeout))
                self.status = status

            def request(self, method, path, body, headers):
                posts.append((method, path, json.loads(body), headers))
                if error:
                    raise error

            def getresponse(self):
                return self

            def read(self, limit):
                return raw[:limit]

            def close(self):
                pass

        return Fake

    def assess(self, response=PASS, status=200, error=None, env=ENV, preclaim=None):
        raw = response if isinstance(response, bytes) else json.dumps(response).encode()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fence = root / "claim"
            if preclaim == "file":
                fence.write_text("ORIGINAL")
            elif preclaim == "symlink":
                fence.symlink_to(root / "not-created")
            result = probe.run(env, fence, self.connect(raw, status, error))
            if preclaim == "file":
                self.assertEqual(fence.read_text(), "ORIGINAL")
            if preclaim == "symlink":
                self.assertFalse((root / "not-created").exists())
        self.assertEqual(set(result), {"status", "reason", "attempts_started"})
        summary = json.dumps(result)
        for sentinel in ("RAW-SENTINEL", SECRET, MODEL, "fixture.invalid", "307", "SYNTHETIC SSLError"):
            self.assertNotIn(sentinel, summary)
        return result

    def reject(self, reason, attempts=1, **kwargs):
        self.assertEqual(self.assess(**kwargs), {"status": "rejected", "reason": reason, "attempts_started": attempts})

    def test_gate_denials_do_not_start_a_request(self):
        keys = (
            "GITHUB_ACTIONS", "GITHUB_REPOSITORY", "GITHUB_EVENT_NAME", "GITHUB_REF", "GITHUB_WORKFLOW_REF",
            "GITHUB_JOB", "GITHUB_RUN_ATTEMPT", "RUNNER_ENVIRONMENT", "GITHUB_SHA", "GITHUB_WORKFLOW_SHA",
            "OPERATOR_APPROVAL_GATE", "OPERATOR_CONTRACT_BUDGET_APPROVED", "APPROVED_REVIEWED_SHA", "GITHUB_RUN_ID",
        )
        for k in keys:
            with self.subTest(key=k):
                self.reject("workflow_or_budget_not_approved", 0, env=ENV | {k: "invalid"})
        self.reject("workflow_or_budget_not_approved", 0, env=ENV | {"RUNNER_DEBUG": "1"})
        self.reject("exact_run_grant_missing_or_wrong", 0, env=ENV | {"OPERATOR_CONTRACT_RUN_GRANT": ""})
        self.reject("exact_run_grant_missing_or_wrong", 0, env=ENV | {"OPERATOR_CONTRACT_RUN_GRANT": "4:" + SHA})
        self.reject("exact_run_grant_missing_or_wrong", 0, env=ENV | {"GITHUB_RUN_ID": "62002"})
        self.reject("exact_run_grant_missing_or_wrong", 0, env=ENV | {"OPERATOR_CONTRACT_RUN_GRANT": RUN + ":" + "f" * 40})
        self.reject("configuration_missing", 0, env=ENV | {"APPROVED_PRIMARY_KEY": ""})
        self.reject("configuration_invalid", 0, env=ENV | {"APPROVED_PRIMARY_URL": "http://fixture.invalid"})
        for p in ("file", "symlink"):
            self.reject("attempt_already_claimed", 0, preclaim=p)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.posts, [])

    def test_normal_exact_request_and_no_local_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            fence = Path(folder) / "once"
            route = self.connect(json.dumps(PASS).encode())
            self.assertEqual(probe.run(ENV, fence, route),
                             {"status": "pass", "reason": "primary_contract_pass", "attempts_started": 1})
            self.assertEqual(probe.run(ENV, fence, route)["reason"], "attempt_already_claimed")
        self.assertEqual(self.calls, [("fixture.invalid", 443, 22)])
        method, path, body, headers = self.posts[0]
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertEqual(set(body), {"model", "messages", "max_tokens", "stream"})
        self.assertEqual(body["messages"], [{"role": "user", "content": probe.GOAL}])
        self.assertEqual((body["model"], body["max_tokens"], body["stream"]), (MODEL, 128, False))
        self.assertEqual(headers["Authorization"], "Bearer " + SECRET)
        self.assertLessEqual(len(self.wire.canonical(body)), 3072)

    def test_fixed_usage_reasons_keep_original_authority(self):
        for usage, reason in [(None, "usage_missing"), ([], "usage_shape_invalid")]:
            self.reject(reason, response=PASS | {"usage": usage})
        self.reject("usage_missing", response={k: v for k, v in PASS.items() if k != "usage"})
        for field, base, max_n in (("prompt_tokens", "prompt_tokens", 4096),
                                   ("completion_tokens", "completion_tokens", 128)):
            for value, suffix in ((None, "missing"), (True, "non_integer"), (1.0, "non_integer"),
                                  ("1", "non_integer"), (-1, "below_bound"), (0, "below_bound"),
                                  (max_n + 1, "above_bound")):
                usage = PASS["usage"] | {field: value}
                with self.subTest(field=field, value=value):
                    self.reject(base + "_" + suffix, response=PASS | {"usage": usage})
            usage = dict(PASS["usage"])
            del usage[field]
            self.reject(base + "_missing", response=PASS | {"usage": usage})
        for i, o in ((1, 1), (4096, 128)):
            self.assertEqual(self.assess(response=PASS | {"usage": {"prompt_tokens": i, "completion_tokens": o}})["status"], "pass")
        self.reject("model_contract_rejected", response=PASS | {"model": "RAW-SENTINEL", "usage": None})
        self.reject("prompt_tokens_missing", response=PASS | {"usage": {"completion_tokens": False}})

    def test_no_follow_or_retry_and_no_untrusted_diagnostics(self):
        self.reject("http_rejected", status=307)
        self.reject("http_rejected", status=429)
        self.reject("transport_unconfirmed", error=ssl.SSLError("SYNTHETIC SSLError"))
        self.reject("response_size_rejected", response=b"x" * 32769)
        self.reject("json_rejected", response=b'{"duplicate":1,"duplicate":2}')
        self.reject("json_rejected", response=b"invalid RAW-SENTINEL")
        self.reject("choices_contract_rejected", response=PASS | {"choices": []})
        self.reject("assistant_role_rejected", response=PASS | {"choices": [{"message": {"role": "user"}}]})
        self.reject("bounded_text_contract_rejected", response=PASS | {
            "choices": [{"finish_reason": "length", "message": PASS["choices"][0]["message"]}]})
        self.reject("bounded_text_contract_rejected", response=PASS | {
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "ok", "tool_calls": [42]}}]})
        self.assertEqual(len(self.calls), 10)
        self.assertEqual(len(self.posts), 10)

    def test_cli_only_fixed_schema_and_no_exception_value(self):
        result = {"status": "rejected", "reason": "local_or_schema_error", "attempts_started": 0}
        with mock.patch.object(probe, "load_locked_client", side_effect=ValueError("RAW-SENTINEL")):
            self.assertEqual(self.assess(), result)
        with mock.patch.object(probe.sys, "argv", ["probe.py", "RAW-SENTINEL", "another"]), redirect_stdout(StringIO()) as out:
            self.assertEqual(probe.main(), 1)
        self.assertEqual(json.loads(out.getvalue()), result)
        self.assertNotIn("RAW-SENTINEL", out.getvalue())


if __name__ == "__main__":
    unittest.main()
