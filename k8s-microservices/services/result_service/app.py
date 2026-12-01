"""单副本结果服务：SQLite 持久化、筛选、分页、统计与 CSV 导出。"""

import csv
import io
import json
import math
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import Response, g, jsonify, request

from common.web import (
    ApiError, base_app, identifier, integer, json_object, normalize_record, timestamp, utc_now,
)


def create_app(config=None):
    app = base_app("result-service")
    app.config["DATABASE_PATH"] = os.getenv("DATABASE_PATH", "data/results.sqlite3")
    app.config.update(config or {})
    database_path = Path(app.config["DATABASE_PATH"])
    database_path.parent.mkdir(parents=True, exist_ok=True)

    @app.errorhandler(sqlite3.Error)
    def database_error(exc):
        app.logger.error("SQLite operation failed: %s", exc)
        payload = {"error": {"code": "DATABASE_UNAVAILABLE", "message": "Database operation failed"}}
        return jsonify(payload), 503

    @contextmanager
    def connection():
        # 每次请求独立连接；busy timeout 容忍短暂写锁，不跨线程复用连接。
        conn = sqlite3.connect(database_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    with connection() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS results (
            task_id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL, task_type TEXT NOT NULL,
            parameters TEXT NOT NULL, status TEXT NOT NULL, result TEXT, error TEXT,
            compute_ms REAL, worker_pod TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_experiment ON results(experiment_id, created_at)")
        conn.commit()

    def decode(row):
        item = dict(row)
        for key in ("parameters", "result", "error"):
            item[key] = json.loads(item[key]) if item[key] is not None else None
        return item

    def filters():
        """只拼接固定字段名；外部值始终通过 SQL 参数绑定。"""
        clauses, values = [], []
        allowed = {"experiment_id", "task_type", "status", "since", "until", "page", "limit"}
        if set(request.args) - allowed:
            raise ApiError("INVALID_INPUT", "Unknown query parameter")
        for field in ("experiment_id", "task_type", "status"):
            value = request.args.get(field)
            if value is not None:
                if field == "experiment_id":
                    identifier(value, field)
                if field == "task_type" and value not in ("prime_count", "sha256"):
                    raise ApiError("INVALID_INPUT", "Invalid task_type filter")
                if field == "status" and value not in ("succeeded", "failed"):
                    raise ApiError("INVALID_INPUT", "Invalid status filter")
                clauses.append(f"{field} = ?")
                values.append(value)
        start = timestamp(request.args["since"]) if "since" in request.args else None
        end = timestamp(request.args["until"]) if "until" in request.args else None
        if start and end and start > end:
            raise ApiError("INVALID_INPUT", "since must be before until")
        for value, operator in ((start, ">="), (end, "<=")):
            if value:
                clauses.append(f"created_at {operator} ?")
                values.append(value)
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), values

    @app.get("/readyz")
    def ready():
        try:
            with connection() as conn:
                conn.execute("SELECT 1 FROM results LIMIT 1").fetchone()
        except sqlite3.Error:
            raise ApiError("DATABASE_UNAVAILABLE", "Database is not ready", 503) from None
        return jsonify(status="ready")

    @app.put("/results/<task_id>")
    def save(task_id):
        identifier(task_id, "task_id")
        g.task_id = task_id
        record = normalize_record(json_object(), task_id)
        record["updated_at"] = utc_now()
        columns = list(record)
        values = [json.dumps(record[key], ensure_ascii=False) if key in ("parameters", "result", "error")
                  and record[key] is not None else record[key] for key in columns]
        updates = ", ".join(f"{key}=excluded.{key}" for key in columns if key not in ("task_id", "created_at"))
        # 主键保证重复写入不会增加记录数，首次创建时间保持不变。
        with connection() as conn:
            conn.execute(
                f"INSERT INTO results ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)}) "
                f"ON CONFLICT(task_id) DO UPDATE SET {updates}", values,
            )
            conn.commit()
            saved = conn.execute("SELECT * FROM results WHERE task_id = ?", (task_id,)).fetchone()
        return jsonify(decode(saved))

    @app.get("/results/<task_id>")
    def get_result(task_id):
        identifier(task_id, "task_id")
        g.task_id = task_id
        with connection() as conn:
            row = conn.execute("SELECT * FROM results WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            raise ApiError("NOT_FOUND", "Task result not found", 404)
        return jsonify(decode(row))

    @app.get("/results")
    def list_results():
        where, values = filters()
        try:
            page = integer(int(request.args.get("page", "1")), "page", 1, 1000000)
            limit = integer(int(request.args.get("limit", "20")), "limit", 1, 100)
        except ValueError:
            raise ApiError("INVALID_INPUT", "page and limit must be integers") from None
        with connection() as conn:
            total = conn.execute("SELECT COUNT(*) FROM results" + where, values).fetchone()[0]
            rows = conn.execute("SELECT * FROM results" + where + " ORDER BY created_at, task_id LIMIT ? OFFSET ?",
                                [*values, limit, (page - 1) * limit]).fetchall()
        return jsonify(items=[decode(row) for row in rows], total=total, page=page, limit=limit)

    @app.get("/results/summary")
    def summary():
        where, values = filters()
        with connection() as conn:
            rows = conn.execute("SELECT status, compute_ms, worker_pod FROM results" + where, values).fetchall()
        successes = [row for row in rows if row["status"] == "succeeded"]
        durations = sorted(row["compute_ms"] for row in successes)
        pods = {}
        for row in successes:
            pods[row["worker_pod"]] = pods.get(row["worker_pod"], 0) + 1
        return jsonify(
            total=len(rows), succeeded=len(successes), failed=len(rows) - len(successes),
            mean_compute_ms=round(sum(durations) / len(durations), 3) if durations else None,
            p95_compute_ms=durations[math.ceil(len(durations) * 0.95) - 1] if durations else None,
            pod_counts=pods,
        )

    @app.get("/results/export.csv")
    def export():
        where, values = filters()
        fields = ["task_id", "experiment_id", "task_type", "parameters", "status", "result", "error",
                  "compute_ms", "worker_pod", "created_at", "updated_at"]

        def generate():
            # 流式输出，避免把整份 CSV 同时放进内存；BOM 便于 Excel 识别 UTF-8。
            output = io.StringIO()
            writer = csv.writer(output)
            yield "\ufeff"
            writer.writerow(fields)
            yield output.getvalue()
            with connection() as conn:
                for row in conn.execute("SELECT * FROM results" + where + " ORDER BY created_at, task_id", values):
                    output.seek(0)
                    output.truncate(0)
                    writer.writerow([row[key] for key in fields])
                    yield output.getvalue()

        return Response(generate(), content_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=results.csv"})

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.getenv("PORT", "8003")), threaded=True)
