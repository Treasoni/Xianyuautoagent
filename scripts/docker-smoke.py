"""Disposable Compose acceptance test. Run --check for local static checks only.

Requires the development PyYAML dependency and a local Linux Docker engine.
A fresh image build may download base images and packages. No model, messaging
or trading services are configured. Exit 2 means Docker was unavailable.
"""

import argparse
import http.client
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def require(value, message):
    if not value:
        raise RuntimeError(message)


def plan(project):
    import yaml

    require(re.fullmatch(r"yuban-smoke-[0-9a-f]{32}", project), "临时项目名无效")
    config = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    # Fail closed if production Compose gains a bind mount, image tag, extra
    # service or external resource. Never invoke Compose on that file directly.
    expected = {
        "services": {
            "yuban": {
                "build": ".",
                "restart": "unless-stopped",
                "ports": ["127.0.0.1:8765:8765"],
                "volumes": ["fish_store:/var/lib/yuban"],
                "security_opt": ["no-new-privileges:true"],
                "stop_grace_period": "30s",
            }
        },
        "volumes": {"fish_store": {}},
    }
    require(config == expected, "Compose 配置已改变，请复核隔离策略后再运行")
    service = config["services"]["yuban"]
    service["ports"] = [{"target": 8765, "host_ip": "127.0.0.1", "protocol": "tcp"}]
    service["restart"] = "no"
    config["volumes"]["fish_store"]["name"] = project + "_fish_store"
    return json.dumps(config)


class LocalCompose:
    def __init__(self, project, config):
        self.project = project
        self.config = config
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
        self.env["COMPOSE_DISABLE_ENV_FILE"] = "1"
        self.context = []

    def docker(self, *args, stdin=None, timeout=30):
        result = subprocess.run(
            ["docker", *self.context, *args], cwd=ROOT, env=self.env, input=stdin,
            encoding="utf-8", errors="replace", capture_output=True, timeout=timeout,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip()[-1200:] or "Docker 命令失败")
        return result.stdout.strip()

    def compose(self, *args, timeout=90):
        # Explicit project, context and stdin config for every command including down.
        return self.docker("compose", "--project-directory", str(ROOT),
                           "-p", self.project, "-f", "-", *args,
                           stdin=self.config, timeout=timeout)

    def preflight(self):
        require(not any(self.env.get(k) for k in ("DOCKER_HOST", "BUILDKIT_HOST", "BUILDX_BUILDER")),
                "检测到自定义 Docker 端点或构建器，请改用本地默认上下文")
        context = json.loads(self.docker("context", "inspect"))[0]
        endpoint = context["Endpoints"]["docker"]["Host"]
        require(endpoint.startswith(("unix:///", "npipe:////./pipe/")), "拒绝连接远程 Docker 引擎")
        self.context = ["--context", context["Name"]]
        self.docker("compose", "version")
        require(self.docker("info", "--format", "{{.OSType}}") == "linux", "需要 Linux 容器引擎")

    def validate(self):
        rendered = json.loads(self.compose("config", "--format", "json"))
        require(rendered["name"] == self.project, "Compose 项目隔离失败")
        volume = rendered["volumes"]["fish_store"]
        require(volume["name"] == self.project + "_fish_store" and not volume.get("external"),
                "数据卷隔离失败")
        port, = rendered["services"]["yuban"]["ports"]
        require(port["host_ip"] == "127.0.0.1" and port.get("published") in (None, "", "0", 0),
                "必须使用回环地址和动态端口")
        label = "label=com.docker.compose.project=" + self.project
        for args in (("ps", "-a"), ("network", "ls"), ("volume", "ls")):
            require(not self.docker(*args, "-q", "--filter", label), "临时项目名已存在")
        for resource in ("volume", "network", "image"):
            existing = self.docker(resource, "ls", "-q", "--filter",
                                   ("reference=" + self.project + "-*" if resource == "image"
                                    else "name=" + self.project))
            require(not existing, "临时资源名称冲突")

    def start(self):
        # A forced recreation also verifies persistence outside the writable layer.
        self.compose("up", "-d", "--no-build", "--force-recreate", "--wait",
                     "--wait-timeout", "120", "yuban", timeout=180)
        container = self.compose("ps", "-q", "yuban")
        require(re.fullmatch(r"[0-9a-f]{12,64}", container), "未找到唯一测试容器")
        info = json.loads(self.docker("inspect", "--type", "container", container))[0]
        require(info["Config"]["Labels"]["com.docker.compose.project"] == self.project,
                "测试容器项目标签不匹配")
        require(info["State"]["Health"]["Status"] == "healthy", "容器健康检查未通过")
        mount, = info["Mounts"]
        require(mount["Type"] == "volume" and mount["Name"] == self.project + "_fish_store"
                and mount["Destination"] == "/var/lib/yuban", "检测到非测试卷")
        binding, = info["NetworkSettings"]["Ports"]["8765/tcp"]
        require(binding["HostIp"] == "127.0.0.1", "端口未限制在本机")
        port = int(binding["HostPort"])
        require(0 < port <= 65535 and port != 8765, "拒绝对默认服务端口执行测试")
        return port


class Session:
    """Direct loopback only. No proxies and no automatic HTTP redirects."""

    def __init__(self, port):
        self.port = port
        self.cookie = ""

    def request(self, path, data=None, *, status=200, raw=False):
        body = data if isinstance(data, bytes) else (
            json.dumps(data).encode() if data is not None else None
        )
        headers = {"Content-Type": "application/json", "X-Requested-With": "fish"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET" if body is None else "POST", path, body, headers)
            response = conn.getresponse()
            payload = response.read()
            require(response.status == status, f"{path} 返回 HTTP {response.status}，期望 {status}")
            if response.getheader("Set-Cookie"):
                cookie = SimpleCookie(response.getheader("Set-Cookie"))
                self.cookie = cookie["fish_session"].OutputString(attrs=[])
            return payload if raw else json.loads(payload)
        finally:
            conn.close()


def exercise(engine):
    client = Session(engine.start())
    call = client.request
    health = call("/api/health")
    require(health["simulation"] and health["status"] == "ok", "非模拟工作台")
    require(b"<html" in call("/", raw=True).lower(), "前端未正确打包")
    require(call("/api/auth")["setup"], "初始数据卷非空，停止测试")
    call("/api/state", status=401)
    password = {"password": secrets.token_urlsafe(32)}
    require(call("/api/setup", password)["authenticated"], "密码初始化失败")
    order = call("/api/sim/orders", {"sku_id": "sku-month", "buyer": "Docker 模拟",
                                     "qty": 1, "request_id": "smoke-order"})
    route = "/api/orders/" + order["id"]
    event = {"order_id": order["id"], "type": "pay", "event_id": "smoke-payment"}
    paid = call("/api/sim/events", event)
    require(paid["status"] == "fulfilled", "模拟付款未完成交付")
    require(call("/api/sim/events", event) == paid, "重复事件改变订单")
    units = call(route)["units"]
    require(len(units) == 1 and units[0]["status"] == "used", "库存未准确扣减")
    backup = call("/api/backup", raw=True)
    print("已验证健康检查、网页、密码、模拟支付及去重。正在重建测试容器。", flush=True)
    client.port = engine.start()
    call("/api/state", status=401)
    call("/api/login", password)
    require(call(route)["units"] == units, "重建后订单或出库记录丢失")
    call("/api/sim/events", {**event, "event_id": "replay"})
    require(call(route)["units"] == units, "付款重放导致重复出库")
    call("/api/pools", {"name": "仅备份之后存在"})
    require(call("/api/restore", backup)["frozen"], "恢复未冻结")
    call("/api/sim/events", event, status=409)
    call("/api/unfreeze", {})
    snapshot = call("/api/state")
    require(not any(p["name"] == "仅备份之后存在" for p in snapshot["pools"]), "恢复未回到备份")
    require(call(route)["units"] == units, "恢复改变已交付库存")
    require(sum(p["used"] for p in snapshot["pools"]) == 1, "库存记录重复")


def main():
    parser = argparse.ArgumentParser(description="使用一次性 Docker Compose 项目验收模拟交易")
    parser.add_argument("--check", action="store_true", help="仅核对隔离配置，不运行 Docker")
    args = parser.parse_args()
    if not args.check and not shutil.which("docker"):
        print("SKIP 未安装 Docker CLI，未运行容器测试。")
        return 2
    project = "yuban-smoke-" + secrets.token_hex(16)
    engine = LocalCompose(project, plan(project))
    if args.check:
        print("静态隔离检查通过，未运行 Docker 引擎。")
        return 0
    try:
        engine.preflight()
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        print(f"SKIP 本地 Docker 或 Compose 不可用，未运行容器测试。{exc}")
        return 2
    engine.validate()
    print(f"正在构建一次性测试项目 {project}", flush=True)
    try:
        engine.compose("build", "yuban", timeout=1800)
        exercise(engine)
    finally:
        print(f"正在清理测试项目 {project}", flush=True)
        engine.compose("down", "--volumes", "--rmi", "local", timeout=120)
    print("PASS Docker 构建、交易、重建和恢复测试通过。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired, OSError) as exc:
        sys.exit(f"FAIL Docker 测试未通过。{exc}")
