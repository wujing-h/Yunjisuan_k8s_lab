"""无状态计算服务：只做计算，历史结果由 result-service 保存。"""

import hashlib
import math
import os
from time import perf_counter

from flask import g, jsonify

from common.web import base_app, json_object, normalize_task, utc_now


def count_primes(n):
    """试除法产生真实 CPU 负载；上限由公共参数校验控制。"""
    count = int(n >= 2)
    for number in range(3, n + 1, 2):
        if all(number % divisor for divisor in range(3, math.isqrt(number) + 1, 2)):
            count += 1
    return count


def repeated_sha256(text, iterations):
    """第 1 轮处理输入的 UTF-8 字节，后续轮处理上一轮的摘要字节。"""
    value = text.encode("utf-8")
    for _ in range(iterations):
        value = hashlib.sha256(value).digest()
    return value.hex()


def create_app(config=None):
    app = base_app("compute-service")
    app.config.update(config or {})

    @app.get("/readyz")
    def ready():
        return jsonify(status="ready")

    @app.post("/compute")
    def compute():
        task = normalize_task(json_object())
        g.task_id = task["task_id"]
        created_at = utc_now()
        started = perf_counter()
        parameters = task["parameters"]
        if task["task_type"] == "prime_count":
            result = {"count": count_primes(parameters["n"])}
        else:
            result = {"digest": repeated_sha256(parameters["text"], parameters["iterations"])}
        return jsonify({
            **task, "status": "succeeded", "result": result, "error": None,
            "compute_ms": round((perf_counter() - started) * 1000, 3),
            "worker_pod": app.config["POD_NAME"], "created_at": created_at,
        })

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.getenv("PORT", "8002")), threaded=True)
