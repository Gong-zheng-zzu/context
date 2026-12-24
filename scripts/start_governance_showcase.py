"""一键启动“忆安企业 Agent 安全治理展示驾驶舱”及其真实 Go 后端。

用法：
    python scripts/start_governance_showcase.py
    python scripts/start_governance_showcase.py --port 18080 --no-browser
    python scripts/start_governance_showcase.py --build   # 先重新编译 bin/yian-server.exe

特点：
  - 运行目录与凭证保险库全部放在系统临时目录，退出自动清理，不污染 git 工作区；
  - 自动配置 reqA / appr1 / appr2 / admB 四个演示账号及角色与租户 scope；
  - 自动检测 Linux Docker 与 golang:1.25-alpine 镜像，可用时启用断网容器沙箱；
  - 启动前刷新 web/data/governance_showcase 快照（若已有复核结果会自动纳入）。
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def find_free_port() -> int:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def detect_docker_sandbox_image() -> str:
    try:
        p_info = subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True, timeout=10)
        p_img = subprocess.run(["docker", "image", "inspect", "golang:1.25-alpine"], capture_output=True, timeout=10)
        if p_info.returncode == 0 and (p_info.stdout or "").strip() == "linux" and p_img.returncode == 0:
            return "golang:1.25-alpine"
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        pass
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=0, help="HTTP 端口（0=自动选择空闲端口）")
    ap.add_argument("--build", action="store_true", help="强制重新编译 Go HTTP 服务")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    ap.add_argument("--no-export", action="store_true", help="不刷新 web/data/governance_showcase 快照")
    args = ap.parse_args()

    if not args.no_export:
        subprocess.run([sys.executable, str(REPO_ROOT / "scripts/export_governance_showcase.py")], cwd=str(REPO_ROOT), check=False)

    bin_path = REPO_ROOT / "bin/yian-server.exe"
    if args.build or not bin_path.exists():
        print("[showcase] building bin/yian-server.exe ...", flush=True)
        env_b = os.environ.copy()
        env_b["CGO_ENABLED"] = "0"
        subprocess.run(["go", "build", "-tags", "http", "-o", str(bin_path), "./cmd/server"],
                       cwd=str(REPO_ROOT), env=env_b, check=True)

    runtime_dir = Path(tempfile.mkdtemp(prefix="yian_showcase_"))
    workspace_dir = runtime_dir / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / "README.txt").write_text("showcase sandbox workspace\n", encoding="utf-8")
    storage_dir = runtime_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    vault_dir = runtime_dir / "vault"

    port = args.port or find_free_port()
    accounts = [
        ("reqA", "Pass-reqA-1001", "evaluator", "tenant-alpha", "ws-alpha"),
        ("appr1", "Pass-appr1-1001", "admin", "tenant-alpha", "ws-alpha"),
        ("appr2", "Pass-appr2-1001", "security_auditor", "tenant-alpha", "ws-alpha"),
        ("appr3", "Pass-appr3-1001", "admin", "tenant-alpha", "ws-alpha"),
        ("admB", "Pass-admB-1001", "admin", "tenant-beta", "ws-beta"),
    ]
    role_creds = ",".join(f"{u}:{p}:{r}" for u, p, r, _, _ in accounts)
    plain_creds = ",".join(f"{u}:{p}" for u, p, _, _, _ in accounts)
    scopes = {u: {"tenant_id": t, "workspace_id": w} for u, _, _, t, w in accounts}
    sandbox_image = detect_docker_sandbox_image()

    env = os.environ.copy()
    for k in list(env):
        if k.startswith("ANTHROPIC_") or k.startswith("DASHSCOPE_") or k.startswith("QDRANT_"):
            env.pop(k, None)
    env.update({
        "HTTP_SERVER_PORT": str(port),
        "HOST": "127.0.0.1",
        "GIN_MODE": "release",
        "JWT_SECRET": secrets.token_hex(32),
        "DEMO_AUTH_CREDENTIALS": plain_creds,
        "DEMO_AUTH_ROLE_CREDENTIALS": role_creds,
        "AUTH_IDENTITY_SCOPES_JSON": json.dumps(scopes),
        "RATE_LIMIT_PER_MIN": "60000",
        "RATE_LIMIT_BURST": "60000",
        "AGENT_GATEWAY_ENABLED": "true",
        "AGENT_GATEWAY_DEFAULT_PROVIDER": "openai",
        "AGENT_GATEWAY_ALLOWED_TOOLS": "read_project_file:medium,list_project_files:low,search_project_text:low,run_sandboxed_command:high,external_publish:critical",
        "AGENT_GATEWAY_OPENAI_MODELS": "qwen2.5:3b",
        "AGENT_TOOL_EXECUTION_ENABLED": "true",
        "AGENT_WORKSPACE_ROOT": str(workspace_dir),
        "AGENT_SANDBOX_DOCKER_IMAGE": sandbox_image,
        "CREDENTIAL_VAULT_DIR": str(vault_dir),
        "CREDENTIAL_VAULT_KEY": secrets.token_hex(32),
        "STORAGE_PATH": str(storage_dir),
        "VECTOR_STORE_TYPE": "local",
        "LOCAL_VECTOR_DIR": str(storage_dir / "vectors"),
        "VECTOR_DB_API_KEY": "dummy-local-vector-key-1234",
        "OLLAMA_HOST": "http://127.0.0.1:11434",
        "EMBEDDING_MODEL": "nomic-embed-text",
        "USER_REPOSITORY_TYPE": "memory",
        "OPENAI_BASE_URL": "http://127.0.0.1:11434/v1",
        "OPENAI_API_KEY": "local-ollama-openai-compatible-key",
    })

    log_path = runtime_dir / "server.log"
    proc = None
    log_f = open(log_path, "w", encoding="utf-8")
    url = f"http://127.0.0.1:{port}/web/governance_showcase.html"
    try:
        proc = subprocess.Popen([str(bin_path)], cwd=str(REPO_ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT)
        deadline = time.time() + 90
        ok = False
        while time.time() < deadline:
            if proc.poll() is not None:
                log_f.flush()
                tail = log_path.read_text(encoding="utf-8", errors="ignore")[-2000:]
                raise RuntimeError(f"server exited early (code={proc.returncode}):\n{tail}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as resp:
                    if resp.status == 200:
                        ok = True
                        break
            except Exception:
                time.sleep(0.5)
        if not ok:
            raise RuntimeError("server did not become healthy within 90s")

        print("=" * 72, flush=True)
        print("忆安企业 Agent 安全治理展示驾驶舱已启动", flush=True)
        print(f"  页面地址: {url}", flush=True)
        print(f"  演示账号: reqA(申请人) / appr1(admin) / appr2(security_auditor) / admB(异租户admin)", flush=True)
        print(f"  沙箱镜像: {sandbox_image or '(未检测到 Docker Linux 镜像，使用进程环境隔离)'}", flush=True)
        print(f"  运行目录: {runtime_dir}（Ctrl+C 退出后自动清理）", flush=True)
        print("=" * 72, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        while True:
            time.sleep(1)
            if proc.poll() is not None:
                print("[showcase] server process exited unexpectedly; see", log_path, flush=True)
                return 1
    except KeyboardInterrupt:
        print("\n[showcase] shutting down...", flush=True)
        return 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        log_f.close()
        shutil.rmtree(runtime_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
