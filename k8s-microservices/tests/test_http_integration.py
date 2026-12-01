"""真实启动三个本机 HTTP 服务，覆盖 JSON 编解码、跨服务调用和保存。"""

from contextlib import ExitStack, contextmanager
import csv
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread

import requests
from werkzeug.serving import make_server

from services.compute_service.app import create_app as compute_app
from services.result_service.app import create_app as result_app
from services.task_service.app import create_app as task_app


@contextmanager
def serve(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_three_real_http_services(tmp_path):
    with ExitStack() as stack:
        compute_url = stack.enter_context(serve(compute_app({"POD_NAME": "http-worker"})))
        result_url = stack.enter_context(serve(result_app({"DATABASE_PATH": str(tmp_path / "http.sqlite3")})))
        task_url = stack.enter_context(serve(task_app({
            "COMPUTE_SERVICE_URL": compute_url, "RESULT_SERVICE_URL": result_url,
        })))
        session = stack.enter_context(requests.Session())
        session.trust_env = False
        response = session.post(task_url + "/tasks", json={
            "task_type": "prime_count", "parameters": {"n": 1000}, "experiment_id": "real-http",
        }, timeout=5)
        assert response.status_code == 201
        data = response.json()
        assert data["result"]["count"] == 168
        assert data["worker_pod"] == "http-worker"
        assert session.get(task_url + "/tasks/" + data["task_id"], timeout=5).json() == data
        summary = session.get(result_url + "/results/summary?experiment_id=real-http", timeout=5).json()
        assert summary["pod_counts"] == {"http-worker": 1}
        assert session.get(result_url + "/results/export.csv", timeout=5).status_code == 200


def test_load_client_records_real_requests_without_overwriting(tmp_path):
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "load.csv"
    with serve(compute_app({"POD_NAME": "load-worker"})) as url:
        command = [sys.executable, str(root / "scripts/load.py"), "--url", url + "/compute",
                   "--duration", "1", "--concurrency", "2", "--n", "100",
                   "--experiment-id", "load-test", "--output", str(output)]
        run = subprocess.run(command, cwd=root, capture_output=True, timeout=15)
        assert run.returncode == 0, run.stderr.decode(errors="replace")
        summary = json.loads(output.with_suffix(".csv.meta.json").read_text(encoding="utf-8"))
        assert summary["requests"] > 0 and summary["failed"] == 0
        assert summary["pod_counts"] == {"load-worker": summary["requests"]}
        with output.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == summary["requests"] and all(float(row["client_ms"]) >= 0 for row in rows)
        # 第二次执行必须拒绝覆盖已有实验原始文件。
        second = subprocess.run(command, cwd=root, capture_output=True, timeout=5)
        assert second.returncode == 2
