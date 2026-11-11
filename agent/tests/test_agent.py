import json

import httpx

from minibricks_agent.main import Agent
from minibricks_agent.runner import LogShipper, final_status


class RecordingClient:
    def __init__(self):
        self.batches = []

    def logs(self, run_id, lines):
        self.batches.append((run_id, list(lines)))


def test_log_shipper_masks_secrets_and_delivers_everything():
    client = RecordingClient()
    shipper = LogShipper(client, "run-1", ["s3cr3t-value", "abc"], interval=0.05)
    for i in range(2500):
        shipper.add("stdout", f"line {i} token=s3cr3t-value")
    shipper.add("stderr", "abc is too short to mask")
    shipper.close()
    lines = [item for _, batch in client.batches for item in batch]
    assert len(lines) == 2501
    assert lines[0]["line"] == "line 0 token=********"
    assert lines[-1] == {"stream": "stderr", "line": "abc is too short to mask"}
    assert all(len(batch) <= 2000 for _, batch in client.batches)


def test_final_status_mapping():
    assert final_status("job", 0, False, None, False, 2048) == ("succeeded", None)
    assert final_status("notebook", 0, False, None, False, 2048) == ("succeeded", "Stopped after being idle.")
    assert final_status("job", 1, False, None, False, 2048) == ("failed", "Exited with code 1.")
    assert final_status("job", 137, False, None, True, 2048)[1].startswith("Out of memory (limit 2048 MB)")
    assert final_status("job", 137, True, None, False, 2048) == ("cancelled", "Cancelled.")
    assert final_status("job", 143, False, 60, False, 2048) == ("failed", "Timed out after 60 seconds.")


class FakeRunner:
    def __init__(self):
        self.started, self.cancelled, self.recovered = [], [], False

    def docker_version(self):
        return "27.0"

    def running_ids(self):
        return ["r-running"]

    def active_count(self):
        return 0

    def recover(self):
        self.recovered = True

    def start(self, payload):
        self.started.append(payload["id"])

    def cancel(self, run_id):
        self.cancelled.append(run_id)

    def cancel_all(self):
        self.cancelled.append("*")


def make_agent(tmp_path, handler, token="mbr_once"):
    runner = FakeRunner()
    agent = Agent("https://mb.example.com/", token, str(tmp_path), address="10.0.0.5", runner=runner)
    agent.client.http = httpx.Client(base_url=agent.url, transport=httpx.MockTransport(handler))
    return agent, runner


def test_register_heartbeat_claim_and_revocation(tmp_path):
    calls = []
    claims = iter(
        [
            httpx.Response(200, json={"run": {"id": "r1", "kind": "job", "name": "train"}}),
            httpx.Response(401, json={"detail": "revoked"}),
        ]
    )

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/agent/v1/register":
            body = json.loads(request.content)
            assert body["registration_token"] == "mbr_once" and body["address"] == "10.0.0.5"
            assert body["specs"]["docker_version"] == "27.0"
            return httpx.Response(
                200,
                json={
                    "machine_id": "m1",
                    "name": "laptop",
                    "project": "churn",
                    "agent_token": "mba_secret",
                    "labels": ["runner"],
                },
            )
        if request.url.path == "/agent/v1/heartbeat":
            assert json.loads(request.content)["running_runs"] == ["r-running"]
            return httpx.Response(200, json={"cancel": ["r-running"], "labels": [], "status": "online"})
        if request.url.path == "/agent/v1/claim":
            return next(claims)
        return httpx.Response(404)

    agent, runner = make_agent(tmp_path, handler)
    assert agent.run() == 3  # stops when the machine is removed
    assert runner.recovered and runner.started == ["r1"]
    assert "r-running" in runner.cancelled and "*" in runner.cancelled
    assert calls[1][2] == "Bearer mba_secret"  # authenticated after registration
    assert not (tmp_path / "agent.json").exists()  # a revoked token is forgotten


def test_saved_state_skips_registration(tmp_path):
    (tmp_path / "agent.json").write_text(
        json.dumps({"url": "https://mb.example.com", "agent_token": "mba_saved"})
    )
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"cancel": []})

    agent, _ = make_agent(tmp_path, handler, token=None)
    assert agent.client.agent_token == "mba_saved"
    agent.heartbeat_once()
    assert seen == ["/agent/v1/heartbeat"]
