# 三个 Python 微服务

| 服务 | 工作 | 本地端口 |
| --- | --- | --- |
| task-service | 接收任务，调用计算并保存结果 | 8001 |
| compute-service | 素数统计、重复 SHA-256 计算 | 8002 |
| result-service | SQLite 保存、查询、统计及 CSV 导出 | 8003 |

下面两种运行方式任选一种。所有命令从本文件所在的 `k8s-microservices` 目录执行。

## 一 直接验证

用于日常开发和检查三个服务的完整调用，要求 Python 3.10+。

### 1 安装依赖 只需首次执行

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

WSL Ubuntu：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
```

已有对应系统的虚拟环境可直接复用。Windows 和 WSL 各自创建自己的虚拟环境。

### 2 打开三个终端 分别启动

三个终端都先进入项目目录。Windows PowerShell 分别执行：

```powershell
# 终端 1：结果服务
.\.venv\Scripts\python.exe -m services.result_service.app
```

```powershell
# 终端 2：计算服务
.\.venv\Scripts\python.exe -m services.compute_service.app
```

```powershell
# 终端 3：接入服务
.\.venv\Scripts\python.exe -m services.task_service.app
```

WSL 中将上述 `.\.venv\Scripts\python.exe` 换为 `.venv/bin/python` 即可。

本地启动会自动使用 `127.0.0.1:8002` 和 `127.0.0.1:8003` 调用后端，无需手动设置环境变量；显式设置的地址仍优先。结果保存到 `data/results.sqlite3`。停止服务按 Ctrl+C，修改代码后重启对应服务。

### 3 发送一次请求

另开 PowerShell：

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8001/tasks -ContentType 'application/json' -Body '{"task_type":"prime_count","parameters":{"n":100},"experiment_id":"smoke-1"}'
```

WSL 中发送同一请求：

```bash
curl -sS http://127.0.0.1:8001/tasks -H 'Content-Type: application/json' -d '{"task_type":"prime_count","parameters":{"n":100},"experiment_id":"smoke-1"}'
```

返回 `status: succeeded`、`result.count: 25` 即完成计算和保存。浏览器打开 `http://127.0.0.1:8003/results` 可查看记录，`http://127.0.0.1:8003/results/summary` 查看统计。

## 二 部署到 minikube

以下均在 WSL Ubuntu 执行。先停止上面的本地服务，释放端口。使用已有 minikube 集群及默认 StorageClass，资源放在独立 namespace `cloud-lab`。

### 1 启动集群并直接构建镜像

```bash
minikube start
minikube image build --all -f services/task_service/Dockerfile -t cloud-lab/task-service:0.1.0 .
minikube image build --all -f services/compute_service/Dockerfile -t cloud-lab/compute-service:0.1.0 .
minikube image build --all -f services/result_service/Dockerfile -t cloud-lab/result-service:0.1.0 .
```

`minikube image build` 直接在节点构建镜像，省去“本地 docker build 后再 image load”的步骤。构建仍需下载基础镜像和 Python 依赖。[官方说明](https://minikube.sigs.k8s.io/docs/commands/image/#minikube-image-build)

### 2 部署并等待就绪

```bash
minikube kubectl -- apply -k k8s/base
minikube kubectl -- wait --for=condition=Available deployment --all -n cloud-lab --timeout=180s
minikube kubectl -- get pods,services,pvc -n cloud-lab
```

正常为：接入 1 个、计算 2 个、结果 1 个 Pod，均就绪；PVC 为 Bound。基础部署不启用 HPA。

### 3 打开访问端口 再发送同一请求

```bash
minikube kubectl -- port-forward service/task-service 8001:8000 -n cloud-lab
```

保持该终端运行，在另一个终端使用上面的 PowerShell 或 curl 请求。仍应得到 `result.count: 25`，`worker_pod` 变为实际计算 Pod 名称。

部署未就绪时查看具体 Pod：

```bash
minikube kubectl -- describe pod POD_NAME -n cloud-lab
minikube kubectl -- logs POD_NAME -n cloud-lab --tail=50
```

更新代码后用新镜像标签重新构建，并修改对应 YAML 的 image 再 apply。`minikube image build` 的镜像可通过 `minikube image ls` 查看。

## 三 后续实验和测试

服务发现、负载均衡、HPA、导出和参数边界见[实验与接口说明](docs/实验与接口说明.md)。

运行自动测试：Windows 使用 `.\.venv\Scripts\python.exe -m pytest -q`，WSL 使用 `.venv/bin/python -m pytest -q`。

本地 HTTP 运行用于验证程序逻辑；K8s 三项能力需在集群内实验。Docker 构建和 minikube 实测仍由使用者按上述步骤执行。
