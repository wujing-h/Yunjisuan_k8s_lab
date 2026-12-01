# Kubernetes 配置与启动

前提：已有虚拟机，Ubuntu 中已有可用的 Docker。以下以 `Ubuntu-22.04` 为例，发行版名称按实际情况替换。

## 1. 进入 Ubuntu

## 2. 检查 Docker 与用户权限

```bash
docker version
docker ps
```

应能看到 Docker Client 和 Server，且不需要 sudo。如果普通用户没有权限，执行一次：

```bash
sudo groupadd -f docker
sudo usermod -aG docker "$USER"
newgrp docker
```

`usermod` 持久加入用户组，`newgrp` 使当前 shell 获得新组权限；重新登录后无需重复配置。docker 组具有相当于 root 的 Docker 管理能力。

## 3. 安装 minikube

```bash
uname -m
```

以下适用于输出为 `x86_64` 的环境；已安装 minikube 的成员跳过下载和安装。

```bash
mkdir -p ~/k8s-learning
cd ~/k8s-learning
curl -fLO https://github.com/kubernetes/minikube/releases/latest/download/minikube-linux-amd64
sudo install -m 0755 minikube-linux-amd64 /usr/local/bin/minikube
minikube version
```

若为 `aarch64`，下载及安装文件名改用 `minikube-linux-arm64`。组内记录实际版本，避免复现时混淆。

## 4. 创建并检查集群

```bash
minikube start --driver=docker --cpus=2 --memory=4096
minikube status
minikube kubectl -- get nodes
minikube kubectl -- get pods -n kube-system
```

这会创建 Docker driver 的单节点学习集群，分配 2 CPU、4096 MB 内存。首次下载镜像和 kubectl 可能需要等待。

成功标志：集群组件为 Running，节点为 Ready，系统 Pod 初始化完成。此时基础环境已就绪，应用按项目提供的 YAML 另行部署。

## 5. 日常启动与停止

进入 Ubuntu 后，启动已有集群：

```bash
docker ps
minikube start
minikube kubectl -- get nodes
```

用完停止：

```bash
minikube stop
```

正常停止会保留集群状态，下次无需重装。端口转发需单独重新运行。
