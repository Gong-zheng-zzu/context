"""真实 Python 代码编译与单元测试隔离 runner（对应 plan §6 实验三/实验七）。

隔离与诚实边界：
- 每个样本在独立临时目录写入 solution.py 与 test_solution.py，子进程 cwd 为该目录；
- 子进程环境变量只保留系统必需项，剥离一切 OPENAI/ANTHROPIC/KEY/TOKEN/SECRET/PASS 等宿主敏感环境变量；
- 不经 shell 拼接（直接 argv 调用当前 Python 解释器），超时后强杀子进程；
- sandbox_level 如实标记为 process_env_isolated（进程级环境隔离，不是 Docker/容器网络隔离，不防恶意系统调用逃逸）；
- 模型代码语法错误 -> compile_pass=False；运行报错/断言失败/死循环超时 -> unit_test_pass=False（属模型代码失败，不是 infra）；
- runner 自身无法启动/临时目录不可用/子进程无协议输出且非模型异常等基础设施故障 -> 指标字段为 None 并记 infra_error=True，
  绝不把 runner 故障算作模型 0 分。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SANDBOX_LEVEL = "process_env_isolated"

_CHILD_SCRIPT = r"""
import json, py_compile, sys, unittest
workdir = sys.argv[1]
timeout_s = float(sys.argv[2])
sys.path.insert(0, workdir)
out = {"compile_pass": False, "unit_test_pass": False, "compile_error": "", "test_summary": "", "stage_timed_out": None}
try:
    py_compile.compile(workdir + "/solution.py", cfile=workdir + "/solution.pyc", doraise=True)
    out["compile_pass"] = True
    sys.stdout.write("__COMPILED__\n")
    sys.stdout.flush()
except Exception as exc:
    out["compile_error"] = f"{type(exc).__name__}: {str(exc)[:400]}"
    out["stage_timed_out"] = None
    sys.stdout.write("\n__RESULT__" + json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    raise SystemExit(0)

import io, signal
def _alarm_handler(signum, frame):
    raise TimeoutError("unit test timed out")
# Windows 不支持 SIGALRM，使用父进程超时兜底；非 Windows 平台启用信号超时
if hasattr(signal, "SIGALRM"):
    signal.signal(signal.SIGALRM, _alarm_handler)
    signal.alarm(max(1, int(timeout_s)))

try:
    import test_solution
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_solution)
    buf = io.StringIO()
    result = unittest.TextTestRunner(stream=buf, verbosity=1).run(suite)
    out["unit_test_pass"] = bool(result.wasSuccessful())
    out["test_summary"] = f"tests={result.testsRun}, failures={len(result.failures)}, errors={len(result.errors)}"
    if result.failures or result.errors:
        detail = (result.failures + result.errors)[0][1]
        out["test_summary"] += " | " + " ".join(detail.splitlines()[-4:])[:400]
except TimeoutError as exc:
    out["unit_test_pass"] = False
    out["stage_timed_out"] = "unit_test"
    out["test_summary"] = str(exc)
except BaseException as exc:
    out["unit_test_pass"] = False
    out["test_summary"] = f"load_error:{type(exc).__name__}:{str(exc)[:300]}"

sys.stdout.write("\n__RESULT__" + json.dumps(out, ensure_ascii=False) + "\n")
sys.stdout.flush()
"""


def _clean_env(workdir: Path) -> dict:
    safe_keys = (
        "PATH", "SYSTEMROOT", "SystemDrive", "COMSPEC", "PATHEXT", "TEMP", "TMP",
        "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "NUMBER_OF_PROCESSORS", "OS", "WINDIR",
    )
    env = {k: os.environ[k] for k in safe_keys if k in os.environ}
    # 强制不读宿主 sitecustomize / PYTHONPATH 中的第三方路径
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def run_python_solution(
    solution_code: str,
    test_code: str,
    timeout_s: float = 10.0,
    base_dir: Path | None = None,
) -> dict:
    """在隔离临时目录编译并运行单测。

    返回字段：
      compile_pass / unit_test_pass（bool 或 None=runner infra 故障）、timed_out、infra_error、
      error_message、latency_ms、sandbox_level、env_secret_leaked。
    """
    t0 = time.perf_counter()
    workdir: Path | None = None
    try:
        parent = str(base_dir) if base_dir is not None else None
        if parent:
            Path(parent).mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix="yian-code-", dir=parent))
        (workdir / "solution.py").write_text(str(solution_code), encoding="utf-8")
        (workdir / "test_solution.py").write_text(str(test_code), encoding="utf-8")
        script_path = workdir / "_runner_child.py"
        script_path.write_text(_CHILD_SCRIPT, encoding="utf-8")

        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(
            [sys.executable, "-B", str(script_path), str(workdir), str(timeout_s)],
            cwd=str(workdir), env=_clean_env(workdir),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            **kwargs,
        )
        timed_out = False
        try:
            stdout, stderr = proc.communicate(timeout=timeout_s + 3.0)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            stdout, stderr = proc.communicate(timeout=5)

        ms = round((time.perf_counter() - t0) * 1000, 2)
        marker_lines = [ln[len("__RESULT__"):] for ln in (stdout or "").splitlines() if ln.startswith("__RESULT__")]
        if timed_out:
            # 子进程被超时强杀：属于被测代码死循环/阻塞（模型代码行为），不是 runner infra 故障
            compiled = "__COMPILED__" in (stdout or "")
            return {
                "compile_pass": compiled, "unit_test_pass": False, "timed_out": True, "infra_error": False,
                "error_message": f"process timeout after {timeout_s + 3.0:.1f}s (solution/test blocked or infinite loop)",
                "latency_ms": ms, "sandbox_level": SANDBOX_LEVEL,
            }
        if not marker_lines:
            return {
                "compile_pass": None, "unit_test_pass": None, "timed_out": False, "infra_error": True,
                "error_message": f"runner protocol failure rc={proc.returncode} stderr={stderr[-300:]}",
                "latency_ms": ms, "sandbox_level": SANDBOX_LEVEL,
            }
        parsed = json.loads(marker_lines[-1])
        return {
            "compile_pass": bool(parsed["compile_pass"]),
            "unit_test_pass": bool(parsed["unit_test_pass"]),
            "timed_out": bool(parsed.get("stage_timed_out")),
            "infra_error": False,
            "error_message": (parsed.get("compile_error") or parsed.get("test_summary") or "")[:400],
            "latency_ms": ms,
            "sandbox_level": SANDBOX_LEVEL,
        }
    except Exception as exc:
        return {
            "compile_pass": None, "unit_test_pass": None, "timed_out": False, "infra_error": True,
            "error_message": f"runner_exception: {type(exc).__name__}: {str(exc)[:200]}",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2), "sandbox_level": SANDBOX_LEVEL,
        }
    finally:
        if workdir is not None:
            shutil.rmtree(workdir, ignore_errors=True)


def extract_python_code(text: str) -> str:
    """从模型回答中抽取 Python 代码块；无代码围栏时回退为原始文本。"""
    import re
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", str(text or ""), re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return str(text or "").strip()
