"""HTTP 约定放在一起，避免三个服务使用不同的字段和校验规则。"""

import json
import logging
import math
import os
import re
import socket
from datetime import datetime, timezone
from uuid import uuid4

import requests
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    """可直接转换成 JSON 响应的预期错误。"""

    def __init__(self, code, message, status=400, **details):
        self.code, self.message, self.status = code, message, status
        self.details = details
        super().__init__(message)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def identifier(value, name):
    """编号只允许短字符串，便于安全地放入 URL、日志和查询条件。"""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value):
        raise ApiError("INVALID_INPUT", f"{name} must be 1-64 letters, digits, dots, underscores or hyphens")
    return value


def integer(value, name, low, high):
    # bool 在 Python 中也是 int，但不应作为计算规模或页码。
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ApiError("INVALID_INPUT", f"{name} must be an integer between {low} and {high}")
    return value


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("INVALID_INPUT", "Request body must be a JSON object")
    return data


def normalize_task(data):
    """接入和计算服务都校验参数；直接压测计算服务时同样有边界。"""
    task_type = data.get("task_type", "prime_count")
    parameters = data.get("parameters", {})
    if not isinstance(parameters, dict):
        raise ApiError("INVALID_INPUT", "parameters must be an object")
    if task_type == "prime_count":
        parameters = {"n": integer(parameters.get("n", 100000), "n", 1, 1000000)}
    elif task_type == "sha256":
        text = parameters.get("text", "cloud-lab")
        if not isinstance(text, str) or len(text.encode("utf-8")) > 4096:
            raise ApiError("INVALID_INPUT", "text must be a string of at most 4096 UTF-8 bytes")
        parameters = {
            "text": text,
            "iterations": integer(parameters.get("iterations", 100000), "iterations", 1, 2000000),
        }
    else:
        raise ApiError("INVALID_INPUT", "task_type must be prime_count or sha256")
    return {
        "task_id": identifier(data.get("task_id", uuid4().hex), "task_id"),
        "experiment_id": identifier(data.get("experiment_id", "manual"), "experiment_id"),
        "task_type": task_type,
        "parameters": parameters,
    }


def timestamp(value):
    """统一转换为 UTC，保证 SQLite 文本时间可以按同一格式比较。"""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone required")
        return parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (AttributeError, TypeError, ValueError):
        raise ApiError("INVALID_INPUT", "Timestamp must be ISO 8601 with a timezone") from None


def normalize_record(data, task_id):
    record = normalize_task({**data, "task_id": task_id})
    status = data.get("status")
    if status not in ("succeeded", "failed"):
        raise ApiError("INVALID_INPUT", "status must be succeeded or failed")
    compute_ms = data.get("compute_ms")
    if compute_ms is not None and (
        isinstance(compute_ms, bool) or not isinstance(compute_ms, (int, float))
        or not math.isfinite(compute_ms) or compute_ms < 0
    ):
        raise ApiError("INVALID_INPUT", "compute_ms must be a finite non-negative number")
    worker = data.get("worker_pod")
    if worker is not None and (not isinstance(worker, str) or not 1 <= len(worker) <= 253):
        raise ApiError("INVALID_INPUT", "worker_pod must be a non-empty string")
    error = data.get("error")
    if error is not None and (not isinstance(error, dict) or not isinstance(error.get("code"), str)
                              or not isinstance(error.get("message"), str)):
        raise ApiError("INVALID_INPUT", "error must contain string code and message")
    if status == "succeeded" and (compute_ms is None or worker is None or data.get("result") is None):
        raise ApiError("INVALID_INPUT", "Successful records require result, compute_ms and worker_pod")
    if status == "failed" and error is None:
        raise ApiError("INVALID_INPUT", "Failed records require error")
    return {
        **record, "status": status, "result": data.get("result"), "error": error,
        "compute_ms": compute_ms, "worker_pod": worker,
        "created_at": timestamp(data.get("created_at", utc_now())),
    }


def http_request(method, url, **kwargs):
    # 每次使用新连接，方便观察 Service 的连接级分流。
    # 集群内部调用不读取宿主机的 HTTP 代理设置。
    with requests.Session() as session:
        session.trust_env = False
        return session.request(method, url, headers={"Connection": "close"}, **kwargs)


def base_app(service):
    app = Flask(service)
    app.config.update(MAX_CONTENT_LENGTH=65536)
    app.json.ensure_ascii = False
    pod = os.getenv("POD_NAME") or socket.gethostname()
    app.config["POD_NAME"] = pod
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    @app.get("/")
    def index():
        return jsonify(service=service, pod=pod, health="/healthz", readiness="/readyz")

    @app.get("/healthz")
    def health():
        # 存活检查只检查自身，不因下游服务故障触发连锁重启。
        return jsonify(status="ok", service=service, pod=pod)

    @app.errorhandler(ApiError)
    def api_error(exc):
        payload = {"error": {"code": exc.code, "message": exc.message}, **exc.details}
        if getattr(g, "task_id", None):
            payload.setdefault("task_id", g.task_id)
        return jsonify(payload), exc.status

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return jsonify(error={"code": "HTTP_ERROR", "message": exc.description}), exc.code

    @app.after_request
    def log_request(response):
        if request.path not in ("/healthz", "/readyz"):
            app.logger.info(json.dumps({
                "service": service, "pod": pod, "task_id": getattr(g, "task_id", None),
                "method": request.method, "path": request.path, "status": response.status_code,
            }, ensure_ascii=False))
        return response

    return app
