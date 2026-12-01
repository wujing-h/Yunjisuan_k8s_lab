import requests

from services.task_service.app import create_app


def test_local_entry_uses_loopback_while_cluster_factory_uses_dns(monkeypatch):
    monkeypatch.delenv("COMPUTE_SERVICE_URL", raising=False)
    monkeypatch.delenv("RESULT_SERVICE_URL", raising=False)
    local = create_app(local=True)
    assert local.config["COMPUTE_SERVICE_URL"] == "http://127.0.0.1:8002"
    assert local.config["RESULT_SERVICE_URL"] == "http://127.0.0.1:8003"
    cluster = create_app()
    assert cluster.config["COMPUTE_SERVICE_URL"] == "http://compute-service:8000"
    assert cluster.config["RESULT_SERVICE_URL"] == "http://result-service:8000"


def test_local_entry_still_respects_explicit_addresses(monkeypatch):
    monkeypatch.setenv("COMPUTE_SERVICE_URL", "http://127.0.0.1:9002")
    monkeypatch.setenv("RESULT_SERVICE_URL", "http://127.0.0.1:9003")
    app = create_app(local=True)
    assert app.config["COMPUTE_SERVICE_URL"] == "http://127.0.0.1:9002"
    assert app.config["RESULT_SERVICE_URL"] == "http://127.0.0.1:9003"


def test_complete_call_and_result_lookup(task_client, result_client):
    response = task_client.post("/tasks", json={
        "task_type": "prime_count", "parameters": {"n": 100}, "experiment_id": "smoke",
    })
    assert response.status_code == 201
    record = response.get_json()
    assert record["result"] == {"count": 25}
    assert task_client.get(f"/tasks/{record['task_id']}").get_json() == record
    assert task_client.get("/tasks?experiment_id=smoke").get_json()["total"] == 1


def test_compute_timeout_is_recorded_as_failure(transport, result_client):
    def timeout_compute(method, url, **kwargs):
        if "compute-service" in url:
            raise requests.Timeout()
        return transport(method, url, **kwargs)
    client = create_app({"TESTING": True, "HTTP_REQUEST": timeout_compute}).test_client()
    response = client.post("/tasks", json={"parameters": {"n": 10}})
    assert response.status_code == 504
    data = response.get_json()
    assert data["result_saved"] is True
    saved = result_client.get(f"/results/{data['task_id']}").get_json()
    assert saved["status"] == "failed" and saved["error"]["code"] == "UPSTREAM_TIMEOUT"


def test_save_failure_is_not_reported_as_success(transport):
    def refuse_results(method, url, **kwargs):
        if "result-service" in url:
            raise requests.ConnectionError()
        return transport(method, url, **kwargs)
    client = create_app({"TESTING": True, "HTTP_REQUEST": refuse_results}).test_client()
    response = client.post("/tasks", json={"parameters": {"n": 10}})
    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "RESULT_SAVE_FAILED"
    assert response.get_json()["result_saved"] is False


def test_invalid_input_does_not_call_downstream():
    def unexpected_call(*args, **kwargs):
        raise AssertionError("Invalid input must not cause an HTTP call")
    client = create_app({"TESTING": True, "HTTP_REQUEST": unexpected_call}).test_client()
    assert client.post("/tasks", json={"parameters": {"n": -1}}).status_code == 400


def test_unknown_task_returns_404(task_client):
    assert task_client.get("/tasks/not-found").status_code == 404
