# 微服务运行与部署

所有命令从 `k8s-microservices` 目录执行。两种方式任选一种。

## 1. 本地 Python

Python 3.10+，WSL 中首次安装：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
```

打开三个终端，各执行一条：

```bash
.venv/bin/python -m services.result_service.app
.venv/bin/python -m services.compute_service.app
.venv/bin/python -m services.task_service.app
```

Windows 用 `python -m venv .venv` 创建环境，以上解释器换为 `.\.venv\Scripts\python.exe`。两个系统各自创建环境。

## 2. minikube 部署（WSL）

先停止本地服务，释放端口。构建需要能访问镜像仓库和 Python 包源；已有镜像可跳过构建。

```bash
minikube start
minikube image build --all -f services/task_service/Dockerfile -t cloud-lab/task-service:0.1.0 .
minikube image build --all -f services/compute_service/Dockerfile -t cloud-lab/compute-service:0.1.0 .
minikube image build --all -f services/result_service/Dockerfile -t cloud-lab/result-service:0.1.0 .
minikube kubectl -- apply -k k8s/base
minikube kubectl -- wait --for=condition=Available deployment --all -n cloud-lab --timeout=180s
minikube kubectl -- get pods,pvc -n cloud-lab
minikube kubectl -- port-forward service/task-service 8001:8000 -n cloud-lab
```

基础部署为接入 1、计算 2、结果 1 个 Pod，PVC 应为 Bound。保持端口转发终端运行，另开终端验证。

## 3. 验证调用

WSL：

```bash
curl -sS http://127.0.0.1:8001/tasks -H 'Content-Type: application/json' -d '{"task_type":"prime_count","parameters":{"n":100},"experiment_id":"smoke-1"}'
```

PowerShell：

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/tasks -ContentType 'application/json' -Body '{"task_type":"prime_count","parameters":{"n":100},"experiment_id":"smoke-1"}'
```

返回 `status: succeeded`、`result.count: 25` 即通过。记录可从 `GET /tasks` 查询；本地数据库为 `data/results.sqlite3`，集群使用 PVC 保存。

修改代码后，本地重启对应服务；集群需构建新标签镜像、修改对应 YAML 的 image，再部署。

测试：`.venv/bin/python -m pytest -q`（Windows 替换解释器）。后续见[实验与接口](docs/实验与接口说明.md)和[任务与进度](../doc/任务与进度.md)。
