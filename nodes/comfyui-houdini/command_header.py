"""
口令(command)头文件工具:解析、校验、组装。

一个"口令"是 commands/ 下的一个 .py 文件,顶部声明一个纯字面量的 HEADER 字典
(参数类型/默认值/下拉选项),下面是函数体。前端读 HEADER 动态生成参数面板;
运行时节点把用户填的参数注入命令源码,组装成一段完整 Python 脚本,走与脚本节点
相同的 MODE_SCRIPT 链路发给服务端。

关键约束:HEADER 必须是纯字面量(能被 ast.literal_eval 解析)。这样在没有
Houdini 的 ComfyUI 进程里可以**静态**读取,不执行任何代码、不 import hou,安全。

------------------------------------------------------------------------------
HEADER 格式:
    HEADER = {
        "label": "Poly Reduce 减面",       # 面板显示名(可选,缺省用文件名)
        "description": "把网格减面到指定百分比",  # 说明(可选)
        "params": {
            "percentage": {"type": "float", "default": 50.0,
                           "min": 0.1, "max": 100.0, "label": "保留百分比"},
            "method":     {"type": "enum",  "default": "auto",
                           "options": ["auto", "edge_collapse"]},
            "out_name":   {"type": "string", "default": "reduced.obj"},
            "keep_side":  {"type": "int",   "default": 0, "min": 0, "max": 1},
            "center":     {"type": "bool",  "default": True},
        },
    }

支持的 type:int / float / string / enum(需 options) / bool

------------------------------------------------------------------------------
命令函数体约定:
    命令脚本读取名为 PARAMS 的全局字典拿参数。节点在发送前会在源码最前面注入
    `PARAMS = {...}`。为了让命令脚本**也能独立 hython 运行**(调试),约定写法:

        _P = {k: v["default"] for k, v in HEADER["params"].items()}
        _P.update(globals().get("PARAMS", {}))   # 节点注入的值覆盖默认

    这样有无 PARAMS 都能跑:节点执行时用用户参数,手动跑时用 HEADER 默认值。
"""

import ast
import json
import os

_COMMANDS_DIR = os.path.join(os.path.dirname(__file__), "commands")

# 面板支持的参数类型
_VALID_TYPES = {"int", "float", "string", "enum", "bool"}


class CommandError(Exception):
    """口令解析/校验/组装出错。消息面向用户,可直接展示。"""
    pass


def list_commands():
    """返回排序后的口令名列表(不含 .py 后缀,排除 README/下划线开头)。"""
    if not os.path.isdir(_COMMANDS_DIR):
        return []
    names = []
    for fn in os.listdir(_COMMANDS_DIR):
        if fn.endswith(".py") and not fn.startswith("_"):
            names.append(fn[:-3])
    return sorted(names)


def _command_path(name):
    """把口令名归一成 commands/ 下的安全路径(只取 basename 防目录穿越)。"""
    safe = os.path.basename(name or "")
    return os.path.join(_COMMANDS_DIR, safe + ".py")


def read_source(name):
    """读取口令源码。找不到抛 CommandError。"""
    path = _command_path(name)
    if not os.path.isfile(path):
        raise CommandError("command not found: %s" % name)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _extract_header_node(source):
    """从源码里找到顶层 `HEADER = {...}` 赋值,返回其 AST 值节点。找不到抛错。"""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        raise CommandError("command has syntax error: %s" % e)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "HEADER":
                    return node.value
    raise CommandError("command has no top-level HEADER dict")


def parse_header(source):
    """
    静态解析源码里的 HEADER 字面量(不执行任何代码),返回校验/归一后的 dict:
        {"label": str, "description": str, "params": {name: spec, ...}}
    每个 spec 至少含 type/default,enum 含 options,数字含 min/max(若声明)。
    """
    value_node = _extract_header_node(source)
    try:
        header = ast.literal_eval(value_node)
    except (ValueError, SyntaxError) as e:
        raise CommandError("HEADER must be a pure literal (no code): %s" % e)

    if not isinstance(header, dict):
        raise CommandError("HEADER must be a dict")

    params_in = header.get("params", {})
    if not isinstance(params_in, dict):
        raise CommandError("HEADER['params'] must be a dict")

    params_out = {}
    for pname, spec in params_in.items():
        if not isinstance(spec, dict):
            raise CommandError("param '%s' spec must be a dict" % pname)
        ptype = spec.get("type")
        if ptype not in _VALID_TYPES:
            raise CommandError(
                "param '%s' has invalid type %r (valid: %s)"
                % (pname, ptype, ", ".join(sorted(_VALID_TYPES))))
        out = {
            "type": ptype,
            "default": spec.get("default"),
            "label": spec.get("label", pname),
        }
        if ptype == "enum":
            opts = spec.get("options")
            if not isinstance(opts, list) or not opts:
                raise CommandError("enum param '%s' needs a non-empty 'options' list" % pname)
            out["options"] = opts
        if ptype in ("int", "float"):
            if "min" in spec:
                out["min"] = spec["min"]
            if "max" in spec:
                out["max"] = spec["max"]
        params_out[pname] = out

    return {
        "label": header.get("label", ""),
        "description": header.get("description", ""),
        "params": params_out,
    }


def read_header(name):
    """按口令名读取并解析 HEADER(供前端 API)。找不到/非法抛 CommandError。"""
    return parse_header(read_source(name))


# ---------------------------------------------------------------------------
# 参数校验/强制类型转换
# ---------------------------------------------------------------------------

def _coerce_one(pname, spec, raw):
    """把单个原始值按 spec 声明的类型强制转换 + 范围校验。返回归一后的值。"""
    ptype = spec["type"]
    try:
        if ptype == "int":
            val = int(raw)
        elif ptype == "float":
            val = float(raw)
        elif ptype == "bool":
            if isinstance(raw, bool):
                val = raw
            else:
                val = str(raw).strip().lower() in ("1", "true", "yes", "on")
        elif ptype == "string":
            val = str(raw)
        elif ptype == "enum":
            val = raw
            if val not in spec["options"]:
                raise CommandError(
                    "param '%s' value %r not in options %s"
                    % (pname, val, spec["options"]))
        else:  # 不会到这,parse_header 已挡
            raise CommandError("param '%s' unknown type %r" % (pname, ptype))
    except (ValueError, TypeError):
        raise CommandError("param '%s' expects %s, got %r" % (pname, ptype, raw))

    # 数字范围裁剪(声明了才裁)
    if ptype in ("int", "float"):
        if "min" in spec and val < spec["min"]:
            val = spec["min"]
        if "max" in spec and val > spec["max"]:
            val = spec["max"]
    return val


def coerce_params(header, kwargs):
    """
    按 header 声明,对 kwargs(前端传来的原始参数)做校验+强制转换。
    缺失的参数用 HEADER 默认值补齐;未知的键忽略。返回归一后的 dict。
    """
    params_spec = header["params"]
    result = {}
    for pname, spec in params_spec.items():
        if pname in kwargs and kwargs[pname] is not None:
            result[pname] = _coerce_one(pname, spec, kwargs[pname])
        else:
            result[pname] = spec["default"]
    return result


# ---------------------------------------------------------------------------
# 组装:command + kwargs_json -> 完整脚本
# ---------------------------------------------------------------------------

def assemble_script(name, kwargs_json):
    """
    读取口令源码,解析 HEADER,把 kwargs_json 里的参数校验/转换后作为
    `PARAMS = {...}` 注入到源码最前面,返回可直接发送执行的完整脚本。

    kwargs_json: 前端序列化的参数 JSON 字符串(允许空/"{}")。
    """
    source = read_source(name)
    header = parse_header(source)

    try:
        raw = json.loads(kwargs_json) if kwargs_json and kwargs_json.strip() else {}
    except json.JSONDecodeError as e:
        raise CommandError("kwargs_json is not valid JSON: %s" % e)
    if not isinstance(raw, dict):
        raise CommandError("kwargs_json must be a JSON object")

    params = coerce_params(header, raw)

    # repr 一个纯数据 dict 是合法且安全的 Python 字面量,可直接拼进源码。
    injected = "PARAMS = %r\n" % (params,)
    return injected + source
