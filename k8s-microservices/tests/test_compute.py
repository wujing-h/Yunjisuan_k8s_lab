import hashlib

import pytest


@pytest.mark.parametrize("n,expected", [(1, 0), (2, 1), (3, 2), (10, 4), (100, 25), (1000, 168)])
def test_known_prime_counts(compute_client, n, expected):
    response = compute_client.post("/compute", json={"task_type": "prime_count", "parameters": {"n": n}})
    assert response.status_code == 200
    data = response.get_json()
    assert data["result"] == {"count": expected}
    assert data["worker_pod"] == "compute-test"
    assert data["compute_ms"] >= 0


def test_hash_bytes_are_rehashed(compute_client):
    expected = hashlib.sha256(hashlib.sha256("你好".encode()).digest()).hexdigest()
    response = compute_client.post("/compute", json={
        "task_type": "sha256", "parameters": {"text": "你好", "iterations": 2},
        "task_id": "task-1", "experiment_id": "hash-run",
    })
    assert response.get_json()["result"]["digest"] == expected
    assert response.get_json()["task_id"] == "task-1"


@pytest.mark.parametrize("payload", [
    [], {"task_type": "unknown"}, {"parameters": []},
    {"parameters": {"n": True}}, {"parameters": {"n": 0}},
    {"parameters": {"n": 1000001}}, {"parameters": {"n": 1.5}},
    {"task_type": "sha256", "parameters": {"iterations": 0}},
    {"task_type": "sha256", "parameters": {"text": "x" * 4097}},
    {"experiment_id": "../../bad"},
])
def test_reject_invalid_or_unbounded_work(compute_client, payload):
    response = compute_client.post("/compute", json=payload)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "INVALID_INPUT"


def test_health_and_json_errors(compute_client):
    assert compute_client.get("/healthz").status_code == 200
    assert compute_client.get("/readyz").status_code == 200
    assert compute_client.get("/missing").is_json
    assert compute_client.post("/compute", data="not json").status_code == 400
