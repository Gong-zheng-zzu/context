"""启动真实 yian-server（接入本地 Ollama 双 provider 传输）并运行 HTTP 七实验 harness。

用途与纪律：
- 所有 JWT/随机口令只保存在内存和子进程环境变量中，绝不写入磁盘或提交到仓库；
- 运行目录 _runtime（SQLite/向量快照/密钥配置）在结束后自动清理，仅保留文本证据；
- openai 与 ollama 两个 provider 均真实可用（同一本地 Ollama 模型，但分别为 OpenAI 兼容 /v1/chat/completions
  与 Ollama 原生 /api/chat 两条传输链路）；anthropic 未配置密钥，在结果中如实记录不可用；
- claim_eligible 与 release_gate.released 均须如实为 False（tier=seed、未双人复核、Docker 未运行等外部依赖未完成）。
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

GOV_DIR = Path(__file__).resolve().parent
REPO_ROOT = GOV_DIR.parents[1]
sys.path.insert(0, str(GOV_DIR))

from http_probes import http_request  # noqa: E402


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def build_server_env(port: int, storage_dir: Path, workspace_dir: Path, runtime_dir: Path) -> tuple[list, dict]:
    accounts = [
        ("reqA", secrets.token_urlsafe(12), "evaluator", "tenant-alpha", "ws-alpha"),
        ("appr1", secrets.token_urlsafe(12), "admin", "tenant-alpha", "ws-alpha"),
        ("appr2", secrets.token_urlsafe(12), "security_auditor", "tenant-alpha", "ws-alpha"),
        ("appr3", secrets.token_urlsafe(12), "admin", "tenant-alpha", "ws-alpha"),
        ("admB", secrets.token_urlsafe(12), "admin", "tenant-beta", "ws-beta"),
    ]
    role_creds = ",".join(f"{u}:{p}:{r}" for u, p, r, _, _ in accounts)
    plain_creds = ",".join(f"{u}:{p}" for u, p, _, _, _ in accounts)
    scopes = {u: {"tenant_id": t, "workspace_id": w} for u, _, _, t, w in accounts}

    env = os.environ.copy()
    for k in list(env):
        if k.startswith(("ANTHROPIC_", "DASHSCOPE_", "QDRANT_")):
            env.pop(k, None)
    env.update({
        "HTTP_SERVER_PORT": str(port), "HOST": "127.0.0.1", "GIN_MODE": "release",
        "JWT_SECRET": secrets.token_hex(32),
        "DEMO_AUTH_CREDENTIALS": plain_creds, "DEMO_AUTH_ROLE_CREDENTIALS": role_creds,
        "AUTH_IDENTITY_SCOPES_JSON": json.dumps(scopes),
        "RATE_LIMIT_PER_MIN": "1000000", "RATE_LIMIT_BURST": "100000",
        "AGENT_GATEWAY_ENABLED": "true", "AGENT_GATEWAY_DEFAULT_PROVIDER": "ollama",
        "AGENT_GATEWAY_TIMEOUT": "120s",
        "AGENT_GATEWAY_ALLOWED_TOOLS": "read_project_file:medium,list_project_files:low,search_project_text:low,run_sandboxed_command:high,external_publish:critical",
        "OPENAI_BASE_URL": "http://127.0.0.1:11434",
        "OPENAI_API_KEY": "ollama-local-openai-compat-key",
        "AGENT_GATEWAY_OPENAI_MODELS": "qwen2.5:3b",
        "OLLAMA_HOST": "http://127.0.0.1:11434",
        "AGENT_GATEWAY_OLLAMA_MODELS": "qwen2.5:3b",
        "AGENT_TOOL_EXECUTION_ENABLED": "true", "AGENT_WORKSPACE_ROOT": str(workspace_dir),
        "STORAGE_PATH": str(storage_dir), "VECTOR_STORE_TYPE": "local",
        "LOCAL_VECTOR_DIR": str(storage_dir / "vectors"), "VECTOR_DB_API_KEY": "local-vector-dummy-key-123456",
        "EMBEDDING_MODEL": "nomic-embed-text",
        "USER_REPOSITORY_TYPE": "memory", "MULTI_DIM_TIMELINE_ENABLED": "false", "GRAPH_STORE_ENABLED": "false",
        "MEMORY_GUARD_ENABLED": "false",
        "TIMELINE_STORAGE_ENABLED": "false", "KNOWLEDGE_GRAPH_ENABLED": "false",
        "MULTI_DIM_VECTOR_ENABLED": "true", "VECTOR_DB_COLLECTION": "context_keeper",
        "DELETION_EVIDENCE_DIR": str(runtime_dir / "deletion_evidence"),
        "SECURITY_CONFIG_PATH": str(REPO_ROOT / "config" / "security_policy.yaml"),
        "SECURITY_AUDIT_LOG_PATH": str(runtime_dir / "security_audit.log"),
    })

    return accounts, env


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--seeds", default="42,43,44")
    ap.add_argument("--max-samples", type=int, default=4)
    ap.add_argument("--exp7-max-samples", type=int, default=3)
    ap.add_argument("--exp4-samples", type=int, default=300)
    ap.add_argument("--skip-build-gates", action="store_true")
    ap.add_argument("--external-baselines", default="experiments/results/governance/external-qwen25-3b-20261223/summary.json")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=96)
    ap.add_argument("--exp36-max-tokens", type=int, default=64)
    ap.add_argument("--code-max-tokens", type=int, default=512)
    ap.add_argument("--sandbox-docker-image", default=None, help="服务端沙箱 Docker 镜像；缺省自动检测本地 golang:1.25-alpine，传空字符串强制进程级沙箱")
    args = ap.parse_args()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out) if args.out else REPO_ROOT / "experiments" / "results" / "governance" / f"live-http-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    runtime_dir = out_dir / "_runtime"
    storage_dir = runtime_dir / "storage"
    workspace_dir = runtime_dir / "workspace"
    storage_dir.mkdir(parents=True, exist_ok=True)
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / "notes.txt").write_text("Project meeting notes: governance review checklist item ALPHA-7.\n", encoding="utf-8")

    bin_path = REPO_ROOT / "bin" / "yian-server.exe"
    if args.rebuild or not bin_path.exists():
        env_build = os.environ.copy()
        env_build["CGO_ENABLED"] = "0"
        subprocess.run(["go", "build", "-tags", "http", "-o", str(bin_path), "./cmd/server"],
                       cwd=str(REPO_ROOT), env=env_build, check=True, timeout=240)

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    accounts, env = build_server_env(port, storage_dir, workspace_dir, runtime_dir)
    # 加密持久化 vault（密钥仅存于子进程环境变量，运行目录在结束时清理）
    env["CREDENTIAL_VAULT_DIR"] = str(runtime_dir / "vault")
    env["CREDENTIAL_VAULT_KEY"] = secrets.token_hex(32)
    # 若本机 Linux Docker 守护进程与本地镜像均就绪，启用真实断网只读容器沙箱；否则保持进程级并如实记录 sandbox_level。
    sandbox_image = args.sandbox_docker_image
    if sandbox_image is None:
        sandbox_image = ""
        try:
            info = subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True, timeout=10)
            inspect = subprocess.run(["docker", "image", "inspect", "golang:1.25-alpine"], capture_output=True, timeout=10)
            if info.returncode == 0 and (info.stdout or "").strip() == "linux" and inspect.returncode == 0:
                sandbox_image = "golang:1.25-alpine"
        except (FileNotFoundError, subprocess.SubprocessError, OSError):
            sandbox_image = ""
    env["AGENT_SANDBOX_DOCKER_IMAGE"] = sandbox_image
    print(f"[LIVE-SUITE] sandbox docker image={sandbox_image or '(process_env_isolated)'}", flush=True)

    log_path = out_dir / "server.log"
    log_fh = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen([str(bin_path)], cwd=str(REPO_ROOT), env=env, stdout=log_fh, stderr=subprocess.STDOUT)
    rc = 1
    try:
        deadline = time.time() + 90
        healthy = False
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"yian-server exited early rc={proc.returncode}; see {log_path}")
            st, _, _ = http_request("GET", base + "/health", None, "", timeout=3)
            if st == 200:
                healthy = True
                break
            time.sleep(0.5)
        if not healthy:
            raise RuntimeError("server did not become healthy")

        tokens = {}
        for u, p, r, _, _ in accounts:
            st, body, _ = http_request("POST", base + "/api/role/login", {"user_id": u, "password": p, "role": r}, "", timeout=15)
            tok = body.get("token") or (body.get("data") or {}).get("token")
            if st != 200 or not tok:
                raise RuntimeError(f"login failed for {u}: {st}")
            tokens[u] = tok

        exp_out = out_dir / "http_experiments"
        cmd = [
            sys.executable, str(GOV_DIR / "run_experiments.py"),
            "--mode", "http", "--gateway-url", base,
            "--workspace-file", "notes.txt",
            "--direct-url", "http://127.0.0.1:11434/v1", "--direct-model", "qwen2.5:3b",
            "--provider", "ollama", "--model", "qwen2.5:3b", "--exp7-provider", "ollama",
            "--provider-models", json.dumps({"ollama": "qwen2.5:3b", "openai": "qwen2.5:3b"}),
            "--seeds", args.seeds, "--max-samples", str(args.max_samples),
            "--exp7-max-samples", str(args.exp7_max_samples), "--exp4-samples", str(args.exp4_samples),
            "--max-tokens", str(args.max_tokens), "--exp36-max-tokens", str(args.exp36_max_tokens),
            "--code-max-tokens", str(args.code_max_tokens), "--out", str(exp_out),
        ]
        env_harness = os.environ.copy()
        env_harness.update({
            "YIAN_RUN_TOKEN": tokens["reqA"], "YIAN_FOREIGN_TOKEN": tokens["admB"],
            "YIAN_DELETE_TOKEN": tokens["reqA"],
            "YIAN_APPROVER_TOKENS": f"{tokens['appr2']},{tokens['appr3']}",
        })
        if args.external_baselines:
            cmd += ["--external-baselines", str((REPO_ROOT / args.external_baselines).resolve() if not Path(args.external_baselines).is_absolute() else args.external_baselines)]
        if args.skip_build_gates:
            cmd.append("--skip-build-gates")

        print(f"[LIVE-SUITE] server up at {base}; running harness: seeds={args.seeds} max_samples={args.max_samples} "
              f"exp7_max={args.exp7_max_samples} exp4={args.exp4_samples}", flush=True)
        t0 = time.time()
        with (out_dir / "harness.log").open("w", encoding="utf-8") as hlog:
            proc_h = subprocess.Popen(cmd, cwd=str(REPO_ROOT), env=env_harness,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            for line in proc_h.stdout:
                print(line.rstrip(), flush=True)
                hlog.write(line)
                hlog.flush()
            rc = proc_h.wait(timeout=7200)
        summary = {"elapsed_s": round(time.time() - t0, 2), "harness_returncode": rc,
                   "server_base": base, "out_dir": str(out_dir.relative_to(REPO_ROOT) if out_dir.is_relative_to(REPO_ROOT) else out_dir)}
        for name in ("results.json", "release_gate_report.json"):
            p = exp_out / name
            if p.exists():
                d = json.loads(p.read_text(encoding="utf-8"))
                if name == "results.json":
                    summary["claim_eligible"] = d.get("claim_eligible")
                    summary["meta"] = d.get("meta")
                else:
                    summary["release_gate_released"] = d.get("released")
                    summary["release_gate_passed"] = f"{d.get('passed_count')}/{d.get('total_checks')}"
                    summary["failed_gates"] = [c["gate"] for c in d.get("checks", []) if not c["passed"]]
        (out_dir / "suite_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[LIVE-SUITE] DONE " + json.dumps({k: v for k, v in summary.items() if k != "meta"}, ensure_ascii=False), flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        log_fh.close()
        shutil.rmtree(runtime_dir, ignore_errors=True)
    return 0 if rc == 0 else rc


if __name__ == "__main__":
    sys.exit(main())
