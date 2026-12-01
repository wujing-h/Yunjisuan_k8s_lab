"""恒定并发的 HTTP 压测客户端，适用于集群内部 Service 路径。

只发请求并保存客户端观察结果，不操作 Deployment 或 HPA。
客户端总耗时与响应中的 compute_ms 分开记录。
"""

import argparse
import csv
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://compute-service:8000/compute")
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=40)
    parser.add_argument("--task-type", choices=["prime_count", "sha256"], default="prime_count")
    parser.add_argument("--n", type=int, default=100000)
    parser.add_argument("--iterations", type=int, default=100000)
    parser.add_argument("--experiment-id", default="load-" + uuid4().hex[:8])
    parser.add_argument("--output", default="/tmp/cloud-lab-load.csv")
    args = parser.parse_args()
    if not 1 <= args.duration <= 3600 or not 1 <= args.concurrency <= 32 or args.timeout <= 0:
        parser.error("duration: 1-3600 seconds; concurrency: 1-32; timeout: positive")
    if not 1 <= args.n <= 1000000 or not 1 <= args.iterations <= 2000000:
        parser.error("n: 1-1000000; iterations: 1-2000000")
    if urlparse(args.url).scheme not in ("http", "https"):
        parser.error("url must use http or https")
    output = Path(args.output)
    metadata = output.with_suffix(output.suffix + ".meta.json")
    if output.exists() or metadata.exists():
        parser.error("Output already exists; choose a new filename for this experiment")
    output.parent.mkdir(parents=True, exist_ok=True)
    parameters = {"n": args.n} if args.task_type == "prime_count" else {
        "text": "cloud-lab", "iterations": args.iterations,
    }
    payload = {"task_type": args.task_type, "parameters": parameters, "experiment_id": args.experiment_id}
    fields = ["started_at", "elapsed_s", "task_id", "http_status", "success", "client_ms",
              "compute_ms", "worker_pod", "error"]
    samples, lock, stop = [], threading.Lock(), threading.Event()
    started = time.perf_counter()
    deadline = started + args.duration

    with output.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()

        def worker():
            while not stop.is_set() and time.perf_counter() < deadline:
                begin = time.perf_counter()
                row = {"started_at": datetime.now(timezone.utc).isoformat(), "elapsed_s": round(begin - started, 3),
                       "http_status": 0, "success": False, "error": ""}
                try:
                    # 新 Session / 新连接：不让连接复用掩盖 Service 分流。
                    with requests.Session() as session:
                        session.trust_env = False
                        response = session.post(args.url, json=payload, timeout=(3, args.timeout),
                                                headers={"Connection": "close"})
                    row["http_status"] = response.status_code
                    data = response.json()
                    row.update({key: data.get(key) for key in ("task_id", "compute_ms", "worker_pod")})
                    row["success"] = response.ok and data.get("status") == "succeeded"
                    if not row["success"]:
                        row["error"] = json.dumps(data.get("error", {}), ensure_ascii=False)
                except (requests.RequestException, ValueError, AttributeError) as exc:
                    row["error"] = type(exc).__name__ + ": " + str(exc)
                row["client_ms"] = round((time.perf_counter() - begin) * 1000, 3)
                with lock:
                    writer.writerow(row)
                    stream.flush()
                    samples.append(row)

        with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
            futures = [executor.submit(worker) for _ in range(args.concurrency)]
            try:
                for future in futures:
                    future.result()
            except KeyboardInterrupt:
                stop.set()
                print("Stopping; waiting for in-flight requests to finish...", flush=True)

    succeeded = [row for row in samples if row["success"]]
    timings = sorted(row["client_ms"] for row in succeeded)
    pods = {}
    for row in succeeded:
        pod = row.get("worker_pod") or "unknown"
        pods[pod] = pods.get(pod, 0) + 1
    summary = {
        "configuration": vars(args), "actual_duration_s": round(time.perf_counter() - started, 3),
        "requests": len(samples), "succeeded": len(succeeded), "failed": len(samples) - len(succeeded),
        "failure_rate": (len(samples) - len(succeeded)) / len(samples) if samples else None,
        "mean_client_ms": round(sum(timings) / len(timings), 3) if timings else None,
        "p95_client_ms": timings[math.ceil(len(timings) * 0.95) - 1] if timings else None,
        "pod_counts": pods,
    }
    metadata.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
