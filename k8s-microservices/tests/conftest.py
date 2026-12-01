"""测试使用临时数据库，绝不触碰实际运行的结果文件。"""

from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

from services.compute_service.app import create_app as compute_app
from services.result_service.app import create_app as result_app
from services.task_service.app import create_app as task_app


@pytest.fixture
def compute_client():
    return compute_app({"TESTING": True, "POD_NAME": "compute-test"}).test_client()


@pytest.fixture
def result_client(tmp_path):
    return result_app({"TESTING": True, "DATABASE_PATH": str(tmp_path / "results.sqlite3")}).test_client()


@pytest.fixture
def transport(compute_client, result_client):
    """HTTP 适配器只用于单元测试；另有真实 HTTP 集成测试覆盖网络调用。"""
    def send(method, url, **kwargs):
        client = compute_client if urlparse(url).hostname == "compute-service" else result_client
        response = client.open(urlparse(url).path, method=method, json=kwargs.get("json"),
                               query_string=kwargs.get("params"))
        return SimpleNamespace(status_code=response.status_code, json=response.get_json)
    return send


@pytest.fixture
def task_client(transport):
    return task_app({"TESTING": True, "HTTP_REQUEST": transport}).test_client()


def sample_record(**changes):
    record = {
        "task_type": "prime_count", "parameters": {"n": 10}, "experiment_id": "run-1",
        "status": "succeeded", "result": {"count": 4}, "error": None,
        "compute_ms": 10.0, "worker_pod": "compute-a", "created_at": "2026-12-01T00:00:00Z",
    }
    return {**record, **changes}
