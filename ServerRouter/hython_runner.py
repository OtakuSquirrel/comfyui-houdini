"""
hython 运行器:负责一次"脚本执行"的全过程。

职责:
  1. 建立任务工作目录 <root>/<user>/task_<随机>/ (含 input / output)
  2. 把请求的输入 zip 解包到 input/
  3. 调用本机 hython.exe 执行用户脚本,注入环境变量
  4. 收集 stdout+stderr 作为日志
  5. 把 output/ 打成 zip 缓存(落盘),读出字节回传
  6. 跑完删掉整个任务目录 —— 仅在非 debug 模式;debug 模式保留全部中间态

这个模块完全不依赖 ComfyUI,也不依赖 HTTP 层 —— 只做"跑一个脚本"这件事。
未来迁移到别的软件时可以整块复用。
"""

import logging
import os
import re
import shutil
import subprocess
import tempfile

import protocol
from config import CONFIG

log = logging.getLogger("ServerRouter.runner")

# 本机 hython 路径、超时、工作根目录:统一由 config.py 加载。
HYTHON_EXE = CONFIG["hython_exe"]
RUN_TIMEOUT = CONFIG["run_timeout"]
# 空字符串 -> 用系统临时目录;否则任务目录建在这个根下。
WORK_ROOT = CONFIG["work_root"] or None
DEBUG = CONFIG["debug"]

_SAFE_USER = re.compile(r"[^A-Za-z0-9_.-]")


def _safe_user(user):
    """把 user 归一成安全的目录名,防目录穿越/非法字符。"""
    u = _SAFE_USER.sub("_", (user or "anonymous").strip()) or "anonymous"
    return u[:64]


class RunResult:
    def __init__(self, ok, log, error, output_zip, output_names):
        self.ok = ok                    # bool
        self.log = log                  # str
        self.error = error              # str
        self.output_zip = output_zip    # bytes(产物 zip,失败时为 b"")
        self.output_names = output_names  # list[str]


def run_script(script_source, input_zip, user="anonymous"):
    """
    执行一段完整 Python 脚本。

    script_source: str      用户脚本源码
    input_zip: bytes        输入文件打包的 zip 原始字节(可为空 b"")
    user: str               用户标识,用于任务目录分区

    返回 RunResult(产物已打成 output_zip 字节)。
    """
    # 任务根:<WORK_ROOT 或 系统temp>/<user>/
    base = os.path.join(WORK_ROOT, _safe_user(user)) if WORK_ROOT else \
        os.path.join(tempfile.gettempdir(), "houdini_router", _safe_user(user))
    os.makedirs(base, exist_ok=True)

    job_dir = tempfile.mkdtemp(prefix="task_", dir=base)
    input_dir = os.path.join(job_dir, protocol.INPUT_DIRNAME)
    output_dir = os.path.join(job_dir, protocol.OUTPUT_DIRNAME)
    os.makedirs(input_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)

    if DEBUG:
        log.info("[debug] task dir (will be KEPT): %s", job_dir)
    else:
        log.info("task dir: %s", job_dir)

    try:
        # 2. 解包输入 zip 到 input/(第3点:服务器接收+解包)
        if input_zip:
            in_zip_path = os.path.join(job_dir, "_inputs.zip")
            with open(in_zip_path, "wb") as f:
                f.write(input_zip)
            extracted = protocol.unzip_path_to_dir(in_zip_path, input_dir)
            log.info("input zip: %d bytes -> extracted %s", len(input_zip), extracted)
            if not DEBUG:
                os.remove(in_zip_path)  # 非 debug:输入 zip 解包后即删

        # 把脚本写成真实文件交给 hython
        script_path = os.path.join(job_dir, "_job_script.py")
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(script_source)

        # 3. 注入环境变量并调用 hython
        env = os.environ.copy()
        env[protocol.ENV_JOB_DIR] = job_dir
        env[protocol.ENV_INPUT_DIR] = input_dir
        env[protocol.ENV_OUTPUT_DIR] = output_dir

        if not os.path.isfile(HYTHON_EXE):
            return RunResult(False, "", "hython not found: %s" % HYTHON_EXE, b"", [])

        log.info("running hython (timeout=%ds) ...", RUN_TIMEOUT)
        proc = subprocess.run(
            [HYTHON_EXE, script_path],
            cwd=job_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=RUN_TIMEOUT,
        )
        log_text = (proc.stdout or "") + (proc.stderr or "")
        ok = proc.returncode == 0
        error = "" if ok else "hython exited with code %d" % proc.returncode
        log.info("hython exit=%d, output files=%s", proc.returncode,
                 os.listdir(output_dir))

        # 4+5. 把 output/ 打成 zip 缓存(落盘),再读回字节
        out_zip_path = os.path.join(job_dir, "_outputs.zip")
        names = protocol.zip_files_to_path(output_dir, None, out_zip_path)
        with open(out_zip_path, "rb") as f:
            output_zip = f.read()
        log.info("output zip: %d bytes, names=%s", len(output_zip), names)

        return RunResult(ok, log_text, error, output_zip, names)

    except subprocess.TimeoutExpired:
        return RunResult(False, "", "script timed out after %ds" % RUN_TIMEOUT, b"", [])
    except Exception as e:
        log.exception("run_script failed")
        return RunResult(False, "", repr(e), b"", [])
    finally:
        # 6. 非 debug:一次请求消费一份任务目录,跑完即清(含 zip 缓存)。
        #    debug:保留整个任务目录供检查,不删。
        if DEBUG:
            log.info("[debug] KEEPING task dir for inspection: %s", job_dir)
        else:
            shutil.rmtree(job_dir, ignore_errors=True)
