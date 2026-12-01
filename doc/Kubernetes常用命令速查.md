# Kubernetes 常用命令速查

在 Ubuntu 中执行，使用 minikube 提供的 kubectl。示例 namespace 为 `demo`；`POD`、`APP`、`SERVICE` 替换为实际名称，`app.yaml` 替换为配置文件路径。

## 集群启停

| 命令 | 作用 |
| --- | --- |
| `minikube start` | 启动已有集群 |
| `minikube status` | 查看集群状态 |
| `minikube stop` | 停止集群，保留状态 |
| `minikube kubectl -- get nodes` | 查看节点 |

## 查看资源

| 命令 | 作用 |
| --- | --- |
| `minikube kubectl -- get namespaces` | 查看 namespace |
| `minikube kubectl -- get pods -n demo` | 查看 Pod |
| `minikube kubectl -- get pods -A` | 查看所有 namespace 的 Pod |
| `minikube kubectl -- get deployments,services -n demo` | 查看部署和 Service |
| `minikube kubectl -- get pods -n demo -o wide` | 显示 Pod IP、所在节点 |
| `minikube kubectl -- get pods -n demo --show-labels` | 显示标签 |

常用参数：`-n` 指定 namespace；`-A` 查看全部；`-o wide` 显示更多信息；`-w` 持续观察；`-l app=名称` 按标签筛选。

## 配置部署

```bash
minikube kubectl -- apply --dry-run=server -f app.yaml
minikube kubectl -- apply -f app.yaml
minikube kubectl -- rollout status deployment/APP -n demo
```

依次为：校验但不保存、正式创建或更新、查看部署结果。文件内应指定 namespace，或在 apply 命令中加 `-n demo`。

手动调整副本数：

```bash
minikube kubectl -- scale deployment APP --replicas=3 -n demo
```

它不会修改本地 YAML。使用文件管理后，优先改文件再 apply。

## 日志与容器操作

| 命令 | 作用 |
| --- | --- |
| `minikube kubectl -- describe pod POD -n demo` | 查看详情和事件 |
| `minikube kubectl -- logs POD -n demo --tail=50` | 查看最近日志 |
| `minikube kubectl -- exec -it POD -n demo -- sh` | 进入容器 shell，exit 退出 |
| `minikube kubectl -- delete pod POD -n demo` | 删除指定 Pod |

## 访问服务

```bash
minikube kubectl -- port-forward service/SERVICE 8080:80 -n demo
```

保持终端运行，浏览器访问 `http://localhost:8080`。Ctrl+C 停止转发，不删除应用；此方式用于调试访问。

查看 Service 的后端地址：

```bash
minikube kubectl -- get endpointslices -n demo -l kubernetes.io/service-name=SERVICE
```
