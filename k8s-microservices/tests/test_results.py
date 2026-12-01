import csv
import io

import pytest

from conftest import sample_record
from services.result_service.app import create_app


def test_upsert_is_one_record_and_preserves_created_time(result_client):
    result_client.put("/results/task-1", json=sample_record())
    response = result_client.put("/results/task-1", json=sample_record(
        compute_ms=30, created_at="2026-12-02T00:00:00Z"))
    assert response.status_code == 200
    assert response.get_json()["created_at"] == "2026-12-01T00:00:00.000Z"
    assert result_client.get("/results").get_json()["total"] == 1
    assert result_client.get("/results/task-1").get_json()["compute_ms"] == 30


def test_pagination_filters_and_timezones(result_client):
    for i in range(3):
        result_client.put(f"/results/task-{i}", json=sample_record(
            experiment_id="other" if i == 2 else "run-1"))
    data = result_client.get("/results?experiment_id=run-1&page=2&limit=1").get_json()
    assert data["total"] == 2
    assert len(data["items"]) == 1
    assert data["items"][0]["task_id"] == "task-1"
    data = result_client.get("/results", query_string={"since": "2026-12-01T08:00:00+08:00"}).get_json()
    assert data["total"] == 3
    assert result_client.get("/results?since=2026-12-02T00:00:00Z").get_json()["total"] == 0


def test_summary_uses_successful_compute_times_and_counts_failures(result_client):
    for i, duration in enumerate([10, 20, 30]):
        result_client.put(f"/results/task-{i}", json=sample_record(
            compute_ms=duration, worker_pod="compute-a" if i < 2 else "compute-b"))
    result_client.put("/results/failed", json=sample_record(
        status="failed", result=None, compute_ms=None, worker_pod=None,
        error={"code": "TIMEOUT", "message": "Timed out"}))
    data = result_client.get("/results/summary?experiment_id=run-1").get_json()
    assert (data["total"], data["succeeded"], data["failed"]) == (4, 3, 1)
    assert data["mean_compute_ms"] == 20
    assert data["p95_compute_ms"] == 30
    assert data["pod_counts"] == {"compute-a": 2, "compute-b": 1}


def test_empty_summary_and_missing_result(result_client):
    data = result_client.get("/results/summary").get_json()
    assert data["total"] == 0 and data["p95_compute_ms"] is None
    assert result_client.get("/results/missing").status_code == 404


def test_csv_filters_and_escaping(result_client):
    result_client.put("/results/hash", json=sample_record(
        task_type="sha256", parameters={"text": "你好,world", "iterations": 1}, result={"digest": "abc"}))
    response = result_client.get("/results/export.csv?task_type=sha256")
    rows = list(csv.DictReader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert len(rows) == 1 and rows[0]["task_id"] == "hash"
    assert "你好,world" in rows[0]["parameters"]


@pytest.mark.parametrize("query", ["page=0", "limit=101", "page=abc", "status=bad", "unknown=x",
                                     "since=2026-12-01", "since=2026-12-03T00:00:00Z&until=2026-12-01T00:00:00Z"])
def test_invalid_filters(result_client, query):
    assert result_client.get("/results?" + query).status_code == 400


@pytest.mark.parametrize("changes", [{"compute_ms": -1}, {"compute_ms": float("nan")},
                                     {"status": "running"}, {"worker_pod": None}])
def test_invalid_records(result_client, changes):
    assert result_client.put("/results/bad", json=sample_record(**changes)).status_code == 400


def test_database_survives_app_restart(tmp_path):
    config = {"TESTING": True, "DATABASE_PATH": str(tmp_path / "persistent.sqlite3")}
    create_app(config).test_client().put("/results/task-1", json=sample_record())
    second = create_app(config).test_client()
    assert second.get("/readyz").status_code == 200
    assert second.get("/results/task-1").get_json()["result"] == {"count": 4}
