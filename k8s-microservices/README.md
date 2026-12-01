# 三个 Python 微服务

任务接入、CPU 计算和 SQLite 结果管理三个服务，使用 Flask，通过 HTTP 通信。代码用于课程实验，可继续按小组分工扩展。

```text
请求 → task-service → compute-service
              ↓
         result-service → SQLite / PVC
```

| 服务 | 主要接口 | 本地开发端口 |
| --- | --- | --- |
| task-service | POST /tasks；GET /tasks；GET /tasks/{task_id} | 8001 |
| compute-service | POST /compute | 8002 |
| result-service | PUT/GET /results/{task_id}；GET /results；GET /results/summary；GET /results/export.csv | 8003 |

三个服务均提供 `/healthz` 和 `/readyz`。容器内统一监听 8000。计算服务支持 `prime_count`、`sha256` 两种任务。

## 1. 在 minikube 部署

下面命令由使用者在 **WSL Ubuntu** 手动执行，工作目录为本 README 所在的 `k8s-microservices`。从 GitHub 克隆整个仓库后，也进入这个子目录。

### 1.1 检查基础环境

```bash
docker ps
minikube status
```

需要一个正常运行、具有默认 StorageClass 的 minikube 集群：

```bash
minikube kubectl -- get nodes
minikube kubectl -- get storageclass
```

本项目使用独立 namespace `cloud-lab`，不修改之前的 `k8s-learning` 示例。

### 1.2 构建三个镜像

每条命令最后的 `.` 表示用整个项目目录作为构建上下文，不能进入单个服务目录再执行。

```bash
docker build -f services/task_service/Dockerfile -t cloud-lab/task-service:0.1.0 .
docker build -f services/compute_service/Dockerfile -t cloud-lab/compute-service:0.1.0 .
docker build -f services/result_service/Dockerfile -t cloud-lab/result-service:0.1.0 .
```

首次构建需要下载 Python 基础镜像和依赖。容器使用 Python 3.12、固定版本 Flask/Requests/Gunicorn；运行时使用单进程、四线程，比较实验时保持这些参数一致。

### 1.3 将镜像载入 minikube

```bash
minikube image load cloud-lab/task-service:0.1.0
minikube image load cloud-lab/compute-service:0.1.0
minikube image load cloud-lab/result-service:0.1.0
```

K8s 配置使用 `imagePullPolicy: Never`，直接使用节点内已载入的镜像，不要求 Docker Hub 账户。若使用非默认 profile，为上述 minikube 命令指定相同的 `-p PROFILE`。

### 1.4 部署基础资源

`-k` 使用 kubectl 内置的 Kustomize，读取 `k8s/base/kustomization.yaml` 聚合配置：

```bash
minikube kubectl -- apply -k k8s/base
minikube kubectl -- rollout status deployment/result-service -n cloud-lab --timeout=180s
minikube kubectl -- rollout status deployment/compute-service -n cloud-lab --timeout=180s
minikube kubectl -- rollout status deployment/task-service -n cloud-lab --timeout=180s
minikube kubectl -- get pods,services,pvc -n cloud-lab
```

基础版：接入服务 1 副本、计算服务 2 副本、结果服务 1 副本。结果 PVC 应为 Bound；所有应用 Pod 应就绪。SQLite 使用单副本和 Recreate 更新方式；初始化容器只为挂载的数据目录设置权限。

若未就绪，先读取实际事件和日志：

```bash
minikube kubectl -- describe pod POD_NAME -n cloud-lab
minikube kubectl -- logs POD_NAME -n cloud-lab --tail=50
```

`POD_NAME` 替换为真实名称。`ErrImageNeverPull` 表示对应镜像尚未正确载入；PVC Pending 时检查默认 StorageClass 和卷事件。

## 2. 验证一次完整调用

一个 Ubuntu 终端运行并保持：

```bash
minikube kubectl -- port-forward service/task-service 8001:8000 -n cloud-lab
```

另一个终端提交任务：

```bash
curl -sS http://127.0.0.1:8001/tasks \
  -H 'Content-Type: application/json' \
  -d '{"task_type":"prime_count","parameters":{"n":100},"experiment_id":"smoke-1"}'
```

预期 HTTP 201，`status` 为 `succeeded`，`result.count` 为 **25**，包含 `task_id`、`compute_ms`、`worker_pod`。调用链已经完成计算和保存。

复制返回的任务编号，替换下面的 `TASK_ID`：

```bash
curl -sS http://127.0.0.1:8001/tasks/TASK_ID
curl -sS 'http://127.0.0.1:8001/tasks?experiment_id=smoke-1&page=1&limit=20'
```

SHA-256 示例：第 1 轮处理输入 UTF-8 字节，后续轮处理上一轮的摘要字节。

```bash
curl -sS http://127.0.0.1:8001/tasks \
  -H 'Content-Type: application/json' \
  -d '{"task_type":"sha256","parameters":{"text":"hello","iterations":100000},"experiment_id":"smoke-1"}'
```

## 3. 查询统计与导出

另开终端保持结果服务的端口转发：

```bash
minikube kubectl -- port-forward service/result-service 8003:8000 -n cloud-lab
```

查询和导出：

```bash
curl -sS 'http://127.0.0.1:8003/results/summary?experiment_id=smoke-1'
mkdir -p artifacts
curl -sS 'http://127.0.0.1:8003/results/export.csv?experiment_id=smoke-1' -o artifacts/smoke-1.csv
```

筛选项：`experiment_id`、`task_type`、`status`、`since`、`until`；时间使用包含时区的 ISO 8601，例如 `2026-12-01T00:00:00Z`。列表额外支持 `page` 和 `limit`（最多 100）。

统计中的 `mean_compute_ms`、`p95_compute_ms` 只使用成功任务的计算耗时，P95 使用 nearest-rank。`pod_counts` 统计成功任务的处理实例。客户端总响应耗时由压测脚本单独记录。

结果保存采用 task_id 主键 upsert：重复写入更新原记录，保留首次创建时间。接入服务每次提交生成新编号；这不等于重复提交会自动合并成同一任务。

## 4. 服务发现和负载均衡

接入服务通过 `http://compute-service:8000` 和 `http://result-service:8000` 调用后端，地址配置在 `k8s/base/task.yaml`。

查看服务后端：

```bash
minikube kubectl -- get pods -n cloud-lab -l app=compute-service -o wide
minikube kubectl -- get endpointslices -n cloud-lab -l kubernetes.io/service-name=compute-service
```

验证分流时从集群内请求 Service。下面在接入 Pod 内运行压测客户端，但请求直接到计算服务，不经过接入 API 或数据库：

```bash
minikube kubectl -- exec deployment/task-service -n cloud-lab -- \
  python scripts/load.py --duration 15 --concurrency 2 --n 10000 \
  --experiment-id lb-1 --output /tmp/lb-1.csv
```

结束后输出 `pod_counts`，检查多个计算 Pod 是否都处理了请求；分布不要求严格相等。输出文件存在时脚本会拒绝覆盖，下一轮改实验编号和输出文件名。

取回原始记录和运行参数：

```bash
minikube kubectl -- exec deployment/task-service -n cloud-lab -- cat /tmp/lb-1.csv > artifacts/lb-1.csv
minikube kubectl -- exec deployment/task-service -n cloud-lab -- cat /tmp/lb-1.csv.meta.json > artifacts/lb-1.meta.json
```

这些临时文件位于接入容器内，Pod 被替换前及时取回。直接计算服务压测不写结果数据库，CSV 是该轮压测的原始数据。

端口转发只用于本机调试，不作为多个 Pod 分流的证据。替换计算 Pod 后，等待新 Pod 就绪，再验证原服务名调用仍然成功。

## 5. 单独启用 HPA

先让基础调用成功，再启用指标：

```bash
minikube addons enable metrics-server
minikube kubectl -- top pods -n cloud-lab
```

刚启动时可能尚无数据，等能看到数值后再应用 HPA：

```bash
minikube kubectl -- apply -f k8s/compute-hpa.yaml
minikube kubectl -- get hpa -n cloud-lab
```

当前初始参数：计算 Pod CPU request 200m、limit 500m；HPA 最少 1、最多 3 副本，CPU 目标 60%，缩容稳定窗口 60 秒。这些是可调整的实验起点，需要校准实际负载和资源容量。

开一个终端观察：

```bash
minikube kubectl -- get hpa -n cloud-lab -w
```

另一个终端施加 CPU 压力：

```bash
minikube kubectl -- exec deployment/task-service -n cloud-lab -- \
  python scripts/load.py --duration 120 --concurrency 4 \
  --task-type sha256 --iterations 500000 \
  --experiment-id hpa-1 --output /tmp/hpa-1.csv
```

同时记录 `top pods` 和实际就绪副本。脚本结束后继续观察缩容，实际等待时间还受采样与控制周期影响。脚本记录实际运行时间，等待在途请求结束可能使其略长于指定时长。

HPA 开启后，不重复 apply 含固定 replicas 的 base，也不手动 scale 同一目标。需要回到固定双副本实验时，明确执行：

```bash
minikube kubectl -- delete hpa compute-service -n cloud-lab
minikube kubectl -- scale deployment compute-service --replicas=2 -n cloud-lab
```

## 6. 本地开发与测试

推荐 Python 3.12+。开发测试也可在 Windows Python 下进行，容器中使用 Linux Gunicorn。

Ubuntu 创建虚拟环境并安装依赖：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

测试覆盖已知计算答案、参数边界、失败记录、结果重复写入、筛选分页、统计、CSV、数据库重启保留、三个真实 HTTP 服务的完整调用，以及部署配置关联。

本地开发需要三个终端，均在项目根目录、激活虚拟环境后执行：

```bash
# 终端 1
python -m services.result_service.app
```

```bash
# 终端 2
python -m services.compute_service.app
```

```bash
# 终端 3：用环境变量覆盖集群内的 Service 地址
export COMPUTE_SERVICE_URL=http://127.0.0.1:8002
export RESULT_SERVICE_URL=http://127.0.0.1:8003
python -m services.task_service.app
```

SQLite 本地文件默认在 `data/results.sqlite3`。Flask 自带服务器只用于本地开发，Dockerfile 里使用 Gunicorn。

## 7. 目录与当前边界

```text
common/                 公共校验、错误格式、日志和 HTTP 工具
services/task_service/  接入与同步调用
services/compute_service/ 两种 CPU 任务
services/result_service/ SQLite、查询、统计和导出
k8s/base/               基础 Deployment / Service / PVC
k8s/compute-hpa.yaml    可选 CPU 型 HPA
scripts/load.py         恒定并发请求与 CSV 记录
tests/                  单元、真实 HTTP 集成及配置检查
```

基础参数边界：素数统计 N 为 1～1,000,000；哈希迭代 1～2,000,000；输入文本最多 4096 UTF-8 字节；请求体最多 64 KiB。接入层计算读取超时默认 30 秒、结果服务读取超时 10 秒，连接超时 3 秒。

结果保存失败时接入层返回错误，不把仅计算成功视为完整任务成功。计算失败会尝试保存失败记录；结果服务也不可用时只能通过返回的 task_id 和日志追踪。基础版没有自动重试，避免重试放大负载或掩盖失败。

本版提供服务、持久化、部署配置和压测客户端。HPA/Service 的集群实测与实验分析由小组继续完成。CPU 计算量、线程、容器限制和节点容量均会影响实验，新增副本不保证吞吐量线性增长。

## 8. GitHub 与数据

Git 仓库根目录为上一层 `lab`，源码位于本子目录。数据库、虚拟环境、临时实验数据和 kubeconfig 已在忽略规则中；正式实验报告的数据可按小组约定整理到单独的受控目录。

更新镜像时建议改用新版本标签，并同步 Docker 构建命令和 YAML，再构建、载入和 apply，便于追踪运行的代码版本。
