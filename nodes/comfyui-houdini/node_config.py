"""
节点侧配置加载(与服务端 Server/config.py 对称,但完全独立)。

读取优先级(从高到低):
    1. 环境变量
    2. 本目录下的 config.json(用户按需修改;分发时只带 config.example.json)
    3. 代码内置默认值

用法:
    from .node_config import CONFIG
    CONFIG["server_url"], CONFIG["user"], CONFIG["timeout"]

节点面板上的输入框默认值来自这里 —— 用户改一次 config.json,
所有 Houdini 节点实例的默认值都跟着变,不用每个节点手填。
"""

import json
import os
import socket

_HERE = os.path.dirname(os.path.abspath(__file__))
_CONFIG_PATH = os.environ.get("HOU_NODE_CONFIG", os.path.join(_HERE, "config.json"))


def _default_user():
    """默认用户标识:用本机计算机名(便于多机/多人区分任务目录与日志)。
    取不到时回退到 'local'。用户可在 config.json / HOU_USER 覆盖。"""
    try:
        name = socket.gethostname().strip()
    except Exception:
        name = ""
    return name or "local"


_DEFAULTS = {
    "server_url": "http://127.0.0.1:8787",
    "user": _default_user(),
    "timeout": 600,
    # 回传模型的缓存根目录;留空则用 ComfyUI 的 output/houdini 子目录。
    "cache_dir": "",
    # 调试模式:true 时保留每次任务的完整缓存目录(发送zip/回传zip/解包全留)
    # 并打日志;false 为收发 zip 用完即删、只保留模型(生产默认)。
    "debug": False,
}

_ENV_KEYS = {
    "server_url": "HOU_ROUTER_URL",
    "user": "HOU_USER",
    "timeout": "HOU_TIMEOUT",
    "cache_dir": "HOU_CACHE_DIR",
    "debug": "HOU_NODE_DEBUG",
}

_INT_KEYS = {"timeout"}
_BOOL_KEYS = {"debug"}


def _to_bool(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _load():
    cfg = dict(_DEFAULTS)
    if os.path.isfile(_CONFIG_PATH):
        try:
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print("[comfyui-houdini config] failed to read %s: %r (using defaults)" % (_CONFIG_PATH, e))
    for key, env_name in _ENV_KEYS.items():
        val = os.environ.get(env_name)
        if val is not None and val != "":
            cfg[key] = val
    for key in _INT_KEYS:
        cfg[key] = int(cfg[key])
    for key in _BOOL_KEYS:
        cfg[key] = _to_bool(cfg[key])
    return cfg


CONFIG = _load()
