"""
ServerRouter 配置加载。

读取优先级(从高到低):
    1. 环境变量        —— 部署时临时覆盖最方便,不改文件
    2. config.json     —— 本机/本服务器的实际配置(不进版本库)
    3. 代码内置默认值   —— 兜底

用法:
    from config import CONFIG
    CONFIG["hython_exe"], CONFIG["host"], CONFIG["port"], CONFIG["run_timeout"]

搬到服务器时,只需在那台机器上放一份 config.json(照 config.example.json 改),
或设对应环境变量,无需改任何 .py。
"""

import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_CONFIG_PATH = os.environ.get("HOU_ROUTER_CONFIG", os.path.join(_HERE, "config.json"))

# 内置默认值(兜底)
_DEFAULTS = {
    "hython_exe": r"C:\Program Files\Side Effects Software\Houdini 21.0.729\bin\hython.exe",
    "host": "127.0.0.1",
    "port": 8787,
    "run_timeout": 600,
    # 每次任务的工作目录(in/out)创建在这个根目录下。
    # 留空字符串则用系统临时目录(tempfile 默认)。
    "work_root": "",
    # 调试模式:true 时保留每次任务的完整目录(输入zip/解包/产物/回传zip都不删)
    # 并逐步打日志,方便进目录检查中间态。false 为用完即删(生产默认)。
    "debug": False,
}

# 每个配置项对应的环境变量名(最高优先级)
_ENV_KEYS = {
    "hython_exe": "HYTHON_EXE",
    "host": "HOU_ROUTER_HOST",
    "port": "HOU_ROUTER_PORT",
    "run_timeout": "HOU_RUN_TIMEOUT",
    "work_root": "HOU_WORK_ROOT",
    "debug": "HOU_DEBUG",
}

_INT_KEYS = {"port", "run_timeout"}
_BOOL_KEYS = {"debug"}


def _to_bool(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _load():
    cfg = dict(_DEFAULTS)

    # 2. config.json 覆盖默认值
    if os.path.isfile(_CONFIG_PATH):
        try:
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print("[config] failed to read %s: %r (using defaults)" % (_CONFIG_PATH, e))

    # 1. 环境变量覆盖一切
    for key, env_name in _ENV_KEYS.items():
        val = os.environ.get(env_name)
        if val is not None and val != "":
            cfg[key] = val

    # 类型归一
    for key in _INT_KEYS:
        cfg[key] = int(cfg[key])
    for key in _BOOL_KEYS:
        cfg[key] = _to_bool(cfg[key])

    return cfg


CONFIG = _load()
