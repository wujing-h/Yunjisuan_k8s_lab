"""接入服务：同步协调计算与持久化，不在进程内保存任务列表。"""

import os
from uuid import uuid4

import requests
from flask import g, jsonify, request

from common.web import (
    ApiError, base_app, http_request, identifier, json_object,
    normalize_record, normalize_task, utc_now,
)


def create_app(config=None, *, local=False):
    app = base_app("task-service")
    # python -m 启动时使用本机地址；Gunicorn/K8s 仍默认使用 Service 名称。
    compute_default = "http://127.0.0.1:8002" if local else "http://compute-service:8000"
    result_default = "http://127.0.0.1:8003" if local else "http://result-service:8000"
    app.config.update(
        COMPUTE_SERVICE_URL=os.getenv("COMPUTE_SERVICE_URL", compute_default),
        RESULT_SERVICE_URL=os.getenv("RESULT_SERVICE_URL", result_default),
        COMPUTE_TIMEOUT=float(os.getenv("COMPUTE_TIMEOUT", "30")),
        RESULT_TIMEOUT=float(os.getenv("RESULT_TIMEOUT", "10")),
        HTTP_REQUEST=http_request,
    )
    app.config.update(config or {})

    def call(service, method, path, **kwargs):
        """区分超时、连接故障与异常响应，避免向客户端返回虚假的成功。"""
        url = app.config[f"{service}_SERVICE_URL"].rstrip("/") + path
        try:
            response = app.config["HTTP_REQUEST"](
                method, url, timeout=(3, app.config[f"{service}_TIMEOUT"]), **kwargs,
            )
        except requests.Timeout:
            raise ApiError("UPSTREAM_TIMEOUT", f"{service.lower()} service timed out", 504) from None
        except requests.RequestException:
            raise ApiError("UPSTREAM_UNAVAILABLE", f"{service.lower()} service unavailable", 503) from None
        try:
            data = response.json()
        except ValueError:
            raise ApiError("UPSTREAM_BAD_RESPONSE", f"{service.lower()} service returned invalid JSON", 502) from None
        if not isinstance(data, dict):
            raise ApiError("UPSTREAM_BAD_RESPONSE", "Upstream response must be an object", 502)
        if response.status_code >= 400:
            # 查询不存在的结果可保留 404，其余下游错误统一作为依赖故障。
            status = 404 if service == "RESULT" and method == "GET" and response.status_code == 404 else 502
            raise ApiError("UPSTREAM_ERROR", f"{service.lower()} service returned HTTP {response.status_code}", status)
        return data

    @app.get("/readyz")
    def ready():
        return jsonify(status="ready")

    @app.post("/tasks")
    def submit():
        # 接入层生成唯一任务号；experiment_id 用来关联一整轮实验。
        task = normalize_task({**json_object(), "task_id": uuid4().hex})
        g.task_id = task["task_id"]
        failure = None
        try:
            raw_record = call("COMPUTE", "POST", "/compute", json=task)
            try:
                record = normalize_record(raw_record, task["task_id"])
            except ApiError:
                raise ApiError("UPSTREAM_BAD_RESPONSE", "Compute response failed validation", 502) from None
            if record["status"] != "succeeded":
                raise ApiError("UPSTREAM_BAD_RESPONSE", "Compute service did not return success", 502)
        except ApiError as exc:
            failure = exc
            record = {
                **task, "status": "failed", "result": None, "compute_ms": None,
                "worker_pod": None, "created_at": utc_now(),
                "error": {"code": exc.code, "message": exc.message},
            }
        try:
            saved = call("RESULT", "PUT", f"/results/{task['task_id']}", json=record)
        except ApiError:
            # 计算成功但保存失败时返回 503，调用者仍能得到关联日志的编号。
            if failure:
                failure.details["result_saved"] = False
                raise failure
            raise ApiError("RESULT_SAVE_FAILED", "Computation finished but result could not be saved", 503,
                           task_id=task["task_id"], result_saved=False) from None
        if failure:
            failure.details["result_saved"] = True
            raise failure
        return jsonify(saved), 201

    @app.get("/tasks/<task_id>")
    def get_task(task_id):
        identifier(task_id, "task_id")
        g.task_id = task_id
        return jsonify(call("RESULT", "GET", f"/results/{task_id}"))

    @app.get("/tasks")
    def list_tasks():
        return jsonify(call("RESULT", "GET", "/results", params=request.args))

    return app


if __name__ == "__main__":
    create_app(local=True).run(host="127.0.0.1", port=int(os.getenv("PORT", "8001")), threaded=True)
