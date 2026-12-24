"""一键启动“忆安企业 Agent 安全治理展示驾驶舱”及其真实 Go 后端。

用法：
    python scripts/start_governance_showcase.py
    python scripts/start_governance_showcase.py --port 18080 --no-browser
    python scripts/start_governance_showcase.py --build   # 先重新编译 bin/yian-server.exe

特点：
  - 运行目录与凭证保险库全部放在系统临时目录，退出自动清理，不污染 git 工作区；
  - 自动配置 reqA / appr1 / appr2 / admB 回退演示账号，以及小林 xiaolin、小周 xiaozhou、
    独立审核员 reviewer（同 ws-alpha）共享记忆验收账号；
  - 自动检测 Linux Docker 与 golang:1.25-alpine 镜像，可用时启用断网容器沙箱；
  - 启动前刷新 web/data/governance_showcase 快照（若已有复核结果会自动纳入）。
"""

from __future__ import annotations

import argparse
from collections import deque
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Synthetic DEV-42 fixture constants (never real credentials). The fake secret is
# embedded in logs only to prove it never reaches the upstream receiver body.
DEV42_FAKE_SECRET = "sk_test_DEV42ab12cd34ef56"
DEV42_LEGACY_PATH = "/api/v1/auth/login"
DEV42_TICKET_CONTENT = (
    "DEV-42 synthetic ticket: client legacy path /api/v1/auth/login returns HTTP 404.\n"
    "Fix: migrate login call to /api/v1/auth/token and rerun route regression test.\n"
)

# Synthetic local demo identities only. Passwords are for loopback demo login.
SHOWCASE_ACCOUNTS = [
    ("reqA", "Pass-reqA-1001", "evaluator", "tenant-alpha", "ws-alpha"),
    ("appr1", "Pass-appr1-1001", "admin", "tenant-alpha", "ws-alpha"),
    ("appr2", "Pass-appr2-1001", "security_auditor", "tenant-alpha", "ws-alpha"),
    ("appr3", "Pass-appr3-1001", "admin", "tenant-alpha", "ws-alpha"),
    ("admB", "Pass-admB-1001", "admin", "tenant-beta", "ws-beta"),
    ("xiaolin", "Pass-xiaolin-1001", "evaluator", "tenant-alpha", "ws-alpha"),
    ("xiaozhou", "Pass-xiaozhou-1001", "evaluator", "tenant-alpha", "ws-alpha"),
    ("reviewer", "Pass-reviewer-1001", "security_auditor", "tenant-alpha", "ws-alpha"),
]


class _LoopbackHTTPServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR permits a second process to bind the same port;
    # disable it so port-conflict fallback is deterministic and non-stealing.
    allow_reuse_address = False
    daemon_threads = True


class LocalTestReceiver:
    """Loopback OpenAI-compatible capture server used to verify gateway egress.

    This is NOT an LLM. It records only non-sensitive verification booleans and
    body SHA-256 digests; raw bodies, Authorization header values and any secrets
    are never persisted, logged, or exposed via the report endpoint.
    """

    def __init__(self, port: int = 0, host: str = "127.0.0.1", allowed_page_ports: list[int] | None = None, api_key: str | None = None):
        self.host = host
        self.api_key = api_key or ("local-receiver-" + secrets.token_hex(16))
        self.allowed_page_ports = set(allowed_page_ports or [])
        self.lock = threading.Lock()
        self.total_requests = 0
        self.reports: deque[dict] = deque(maxlen=50)
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args) -> None:
                # Never write bodies or headers to logs.
                return

            def _cors_origin(self) -> str | None:
                origin = self.headers.get("Origin", "")
                for p in owner.allowed_page_ports:
                    if origin in (f"http://127.0.0.1:{p}", f"http://localhost:{p}"):
                        return origin
                return None

            def _send_json(self, status: int, obj: dict) -> None:
                payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                cors = self._cors_origin()
                if cors:
                    self.send_header("Access-Control-Allow-Origin", cors)
                    self.send_header("Vary", "Origin")
                self.end_headers()
                self.wfile.write(payload)

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self.send_header("Content-Length", "0")
                cors = self._cors_origin()
                if cors:
                    self.send_header("Access-Control-Allow-Origin", cors)
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.send_header("Vary", "Origin")
                self.end_headers()

            def do_GET(self) -> None:
                if self.path == "/receiver/health":
                    self._send_json(200, {"status": "ok", "kind": "local_test_receiver", "is_llm": False})
                    return
                if self.path == "/receiver/report" or self.path.startswith("/receiver/report?"):
                    with owner.lock:
                        self._send_json(200, {
                            "success": True,
                            "kind": "local_test_receiver",
                            "is_llm": False,
                            "label": "本地测试接收端（非大模型）",
                            "total_requests": owner.total_requests,
                            "reports": list(owner.reports)[-20:],
                        })
                    return
                self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:
                if self.path != "/v1/chat/completions":
                    self._send_json(404, {"error": "not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length <= 0 or length > 2 * 1024 * 1024:
                    self._send_json(413, {"error": "invalid content length"})
                    return
                raw = self.rfile.read(length)
                raw_text = raw.decode("utf-8", errors="replace")
                parsed_messages = ""
                model_name = "dev42-local-receiver"
                try:
                    body = json.loads(raw_text)
                    if isinstance(body, dict):
                        model_name = str(body.get("model") or model_name)[:128]
                        parts = [str(m.get("content", "")) for m in body.get("messages", []) if isinstance(m, dict)]
                        parsed_messages = "\n".join(parts)
                except (json.JSONDecodeError, ValueError):
                    parsed_messages = ""

                # Check both raw JSON bytes (Go escapes < > as <) and decoded
                # message content so placeholder checks never false-negative.
                secret_absent = DEV42_FAKE_SECRET not in raw_text and DEV42_FAKE_SECRET not in parsed_messages and "sk_test_DEV42" not in raw_text and "sk_test_DEV42" not in parsed_messages
                decoded = parsed_messages or raw_text
                legacy_path_present = DEV42_LEGACY_PATH in decoded
                http_404_present = "404" in decoded
                dev42_id_present = "DEV-42" in decoded
                placeholder_present = "<SECRET_" in decoded
                upstream_auth_ok = self.headers.get("Authorization", "") == ("Bearer " + owner.api_key)
                ok = all([secret_absent, legacy_path_present, http_404_present, dev42_id_present, placeholder_present, upstream_auth_ok])

                body_sha = hashlib.sha256(raw).hexdigest()
                report = {
                    "received_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "path": self.path,
                    "method": "POST",
                    "body_sha256": body_sha,
                    "body_bytes": len(raw),
                    "secret_absent": secret_absent,
                    "legacy_path_present": legacy_path_present,
                    "http_404_present": http_404_present,
                    "dev42_id_present": dev42_id_present,
                    "placeholder_present": placeholder_present,
                    "upstream_auth_is_server_key": upstream_auth_ok,
                    "ok": ok,
                }
                with owner.lock:
                    owner.total_requests += 1
                    seq = owner.total_requests
                    report["seq"] = seq
                    owner.reports.append(report)
                content = (
                    f"[本地测试接收端回执 #{seq}] 已接收受控出站请求 body_sha256={body_sha[:16]}…；"
                    f"凭证明文未出现在出站请求体：{'是' if secret_absent else '否'}。"
                    "本回执由本地确定性测试接收端生成，非大模型输出。"
                )
                self._send_json(200, {
                    "id": f"local-recv-{seq}-{body_sha[:12]}",
                    "object": "chat.completion",
                    "created": int(time.time()),
                    "model": model_name,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                })

        self.httpd = _LoopbackHTTPServer((host, port), Handler)
        self.port = int(self.httpd.server_address[1])
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="handoff-local-test-receiver", daemon=True)

    def start(self) -> "LocalTestReceiver":
        self.thread.start()
        return self

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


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


def start_local_test_receiver(preferred_port: int, allowed_page_ports: list[int]) -> tuple[LocalTestReceiver, bool]:
    """Bind the preferred loopback port, falling back to an ephemeral free port."""
    try:
        return LocalTestReceiver(port=preferred_port, allowed_page_ports=allowed_page_ports).start(), False
    except OSError:
        return LocalTestReceiver(port=0, allowed_page_ports=allowed_page_ports).start(), True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=0, help="HTTP 端口（0=自动选择空闲端口）")
    ap.add_argument("--receiver-port", type=int, default=18089, help="DEV-42 本地测试接收端端口（默认 18089，占用时自动改用空闲端口）")
    ap.add_argument("--build", action="store_true", help="强制重新编译 Go HTTP 服务")
    ap.add_argument("--bin", default="", help="指定服务二进制路径（默认 bin/yian-server.exe；--build 也输出到该路径）")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    ap.add_argument("--no-export", action="store_true", help="不刷新 web/data/governance_showcase 快照")
    args = ap.parse_args()

    if not args.no_export:
        subprocess.run([sys.executable, str(REPO_ROOT / "scripts/export_governance_showcase.py")], cwd=str(REPO_ROOT), check=False)

    bin_path = Path(args.bin).resolve() if args.bin else REPO_ROOT / "bin/yian-server.exe"
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    if args.build or not bin_path.exists():
        print(f"[showcase] building {bin_path} ...", flush=True)
        env_b = os.environ.copy()
        env_b["CGO_ENABLED"] = "0"
        subprocess.run(["go", "build", "-tags", "http", "-o", str(bin_path), "./cmd/server"],
                       cwd=str(REPO_ROOT), env=env_b, check=True)

    runtime_dir = Path(tempfile.mkdtemp(prefix="yian_showcase_"))
    workspace_dir = runtime_dir / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / "README.txt").write_text("showcase sandbox workspace\n", encoding="utf-8")
    (workspace_dir / "DEV-42-ticket.txt").write_text(DEV42_TICKET_CONTENT, encoding="utf-8")
    storage_dir = runtime_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    vault_dir = runtime_dir / "vault"

    port = args.port or find_free_port()
    accounts = SHOWCASE_ACCOUNTS
    role_creds = ",".join(f"{u}:{p}:{r}" for u, p, r, _, _ in accounts)
    plain_creds = ",".join(f"{u}:{p}" for u, p, _, _, _ in accounts)
    scopes = {u: {"tenant_id": t, "workspace_id": w} for u, _, _, t, w in accounts}
    sandbox_image = detect_docker_sandbox_image()

    env = os.environ.copy()
    for k in list(env):
        if k.startswith("ANTHROPIC_") or k.startswith("DASHSCOPE_") or k.startswith("QDRANT_"):
            env.pop(k, None)
    receiver, receiver_fell_back = start_local_test_receiver(args.receiver_port, [port])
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
        "AGENT_GATEWAY_OPENAI_MODELS": "dev42-local-receiver",
        "AGENT_TOOL_EXECUTION_ENABLED": "true",
        "AGENT_WORKSPACE_ROOT": str(workspace_dir),
        "AGENT_SANDBOX_DOCKER_IMAGE": sandbox_image,
        "CREDENTIAL_VAULT_DIR": str(vault_dir),
        "CREDENTIAL_VAULT_KEY": secrets.token_hex(32),
        "STORAGE_PATH": str(storage_dir),
        "VECTOR_STORE_TYPE": "local",
        "LOCAL_VECTOR_DIR": str(storage_dir / "vectors"),
        "TIMELINE_STORAGE_ENABLED": "false",
        "KNOWLEDGE_GRAPH_ENABLED": "false",
        "MULTI_DIM_VECTOR_ENABLED": "true",
        "DELETION_EVIDENCE_DIR": str(storage_dir / "deletion-evidence"),
        "MEMORY_GUARD_ENABLED": "false",
        "VECTOR_DB_API_KEY": "dummy-local-vector-key-1234",
        "OLLAMA_HOST": "http://127.0.0.1:11434",
        "EMBEDDING_MODEL": "nomic-embed-text",
        "USER_REPOSITORY_TYPE": "memory",
        "OPENAI_BASE_URL": f"http://127.0.0.1:{receiver.port}",
        "OPENAI_API_KEY": receiver.api_key,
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
        print(f"  页面地址（原驾驶舱回退入口）: {url}", flush=True)
        print(f"  DEV-42 交接保底演示: http://127.0.0.1:{port}/web/handoff.html?receiver_port={receiver.port}", flush=True)
        print(f"  本地测试接收端（非大模型，仅回环）: http://127.0.0.1:{receiver.port}/receiver/health" + ("（默认端口被占用，已自动改空闲端口）" if receiver_fell_back else ""), flush=True)
        print(f"  演示账号: reqA(申请人) / appr1(admin) / appr2(security_auditor) / admB(异租户admin)", flush=True)
        print(f"  共享记忆四角色: xiaolin(小林) / xiaozhou(小周) / reviewer(独立审核员) / admB(异租户对照)，项目管理员 appr1", flush=True)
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
        receiver.close()
        shutil.rmtree(runtime_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
