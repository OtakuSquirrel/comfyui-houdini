"""
ComfyUI 插件:Houdini 桥接节点(模式2 —— 完整 Python 脚本)

设计原则:节点只是一个"壳",负责打包请求、发给 Server、接收产物。
不含任何 Houdini 逻辑。

文件收发(对应设计里的 6 个环节,本文件负责 1 / 2 / 6):
  1. 输入:用户指定一个本地绝对路径的文件(可选)。
  2. 本机打包缓存:把输入文件打成 zip 落盘到缓存目录,再随请求二进制直传。
  6. 回传落盘:服务端产物 zip 回传后,落盘到缓存目录并解包出模型文件(模型保留,
     zip 缓存用完即删)。

解耦说明:
  - 与 Server 通信只用 urllib(标准库)+ 本目录的 protocol.py 契约,
    不 import 服务端代码。
  - 唯一的 ComfyUI 依赖是 `folder_paths`(定位缓存目录),已用 try/except 包住
    并标注 [COMFYUI-DEP];迁移到别的宿主时只需换这一处。
"""

import logging
import os
import shutil
import tempfile
import time
import urllib.request

# 同目录下的通信契约 + 节点侧配置。
# 兼容"作为包加载"(ComfyUI)和"作为脚本直接跑"(本地测试)两种情形。
try:
    from . import protocol
    from . import command_header
    from .node_config import CONFIG
except ImportError:
    import protocol
    import command_header
    from node_config import CONFIG

log = logging.getLogger("comfyui-houdini")
DEBUG = CONFIG.get("debug", False)

# [COMFYUI-DEP] 缓存根目录:优先用 config 里配的 cache_dir;否则放 ComfyUI 的
# output/houdini 子目录(专属缓存空间,不污染 output 根);再不行回退到本目录。
def _cache_root():
    configured = CONFIG.get("cache_dir", "").strip()
    if configured:
        return configured
    try:
        import folder_paths
        return os.path.join(folder_paths.get_output_directory(), "houdini")
    except Exception:
        return os.path.join(os.path.dirname(__file__), "houdini_cache")


# [COMFYUI-DEP] ComfyUI 的 output 根目录。ComfyUI 原生的 Preview3D 节点通过
# /view 接口取文件,而 /view 只认 output/input/temp 受管目录下的"文件名"
# (子目录被 basename 削掉)。所以要预览的模型必须放在 output 根。
# 返回 None 表示当前环境没有 ComfyUI(纯本机测试),此时不产出预览副本。
def _output_root():
    try:
        import folder_paths
        return folder_paths.get_output_directory()
    except Exception:
        return None


# ComfyUI Preview3D 支持的 3D 网格/模型扩展名(见 comfy_extras/nodes_load_3d.py)。
_PREVIEWABLE_EXT = {".gltf", ".glb", ".obj", ".fbx", ".stl", ".ply", ".splat", ".spz", ".ksplat", ".usdz"}


DEFAULT_SERVER = CONFIG["server_url"]

DEFAULT_SCRIPT = '''\
import hou, os

# 输入在 HOU_INPUT_DIR,产物写到 HOU_OUTPUT_DIR。
out_dir = os.environ["HOU_OUTPUT_DIR"]
out_path = os.path.join(out_dir, "box.obj")

geo = hou.node("/obj").createNode("geo", "box_geo")
box = geo.createNode("box", "box1")
rop = geo.createNode("rop_geometry", "geo_export")
rop.parm("sopoutput").set(out_path)
rop.parm("soppath").set(box.path())
rop.render()

print("exported:", out_path)
'''


def _post_frame(server_url, meta, zip_bytes, timeout):
    """二进制直传:发送分帧 body,返回 (resp_meta, resp_zip_bytes)。"""
    body = protocol.encode_frame(meta, zip_bytes)
    req = urllib.request.Request(
        server_url.rstrip("/") + protocol.ENDPOINT_RUN,
        data=body,
        headers={"Content-Type": "application/octet-stream"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return protocol.decode_frame(resp.read())


def _send_script_job(script, server_url, user, timeout, input_file=""):
    """
    执行一次"脚本任务"的完整节点侧流程,两个节点(RunScript / Exec)共用:
      1&2. 准备输入文件、打成 zip 缓存(落盘)
      发送(MODE_SCRIPT) + 接收
      6.   产物 zip 落盘、解包出模型
      预览副本拷到 output 根供 Preview3D 连接

    返回 (log_text, output_paths_str, preview_name) —— 与节点 RETURN 一致。
    口令节点在调用前已把 command 组装成完整脚本,所以这里对两种模式都只是"发脚本"。
    """
    # 每次任务一个独立缓存子目录:<cache_root>/<user>/<时间戳_随机>/
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base = os.path.join(_cache_root(), user or "local")
    os.makedirs(base, exist_ok=True)
    task_dir = tempfile.mkdtemp(prefix="%s_" % stamp, dir=base)
    if DEBUG:
        log.info("[debug] node task dir (will be KEPT): %s", task_dir)

    try:
        # --- 1 & 2:准备输入,打成 zip 缓存(落盘)---
        input_names = []
        input_zip = b""
        if input_file.strip():
            if not os.path.isfile(input_file):
                return ("[error] input_file not found: %s" % input_file, "", "")
            # 把输入文件收进一个 staging 目录再打包
            stage = os.path.join(task_dir, "_send")
            os.makedirs(stage, exist_ok=True)
            shutil.copy2(input_file, os.path.join(stage, os.path.basename(input_file)))
            send_zip_path = os.path.join(task_dir, "_send.zip")
            input_names = protocol.zip_files_to_path(stage, None, send_zip_path)
            with open(send_zip_path, "rb") as f:
                input_zip = f.read()
            if DEBUG:
                log.info("[debug] input zip kept: %s (%d bytes), names=%s",
                         send_zip_path, len(input_zip), input_names)
            else:
                # 非 debug:zip 缓存用完即删(内容已在内存待发)
                os.remove(send_zip_path)
                shutil.rmtree(stage, ignore_errors=True)

        meta = {
            "user": user,
            "mode": protocol.MODE_SCRIPT,
            "script": script,
            "input_names": input_names,
        }

        # --- 发送 + 接收 ---
        try:
            resp_meta, resp_zip = _post_frame(server_url, meta, input_zip, timeout)
        except Exception as e:
            return ("[request failed] %r" % e, "", "")

        log_text = resp_meta.get("log", "")
        if not resp_meta.get("ok"):
            return ("[error] %s\n%s" % (resp_meta.get("error", ""), log_text), "", "")

        # --- 6:产物 zip 落盘缓存,解包出模型(模型保留;非 debug 时 zip 用完即删)---
        models_dir = os.path.join(task_dir, "models")
        saved = []
        if resp_zip:
            recv_zip_path = os.path.join(task_dir, "_recv.zip")
            with open(recv_zip_path, "wb") as f:
                f.write(resp_zip)
            names = protocol.unzip_path_to_dir(recv_zip_path, models_dir)
            if DEBUG:
                log.info("[debug] recv zip kept: %s (%d bytes), models=%s",
                         recv_zip_path, len(resp_zip), names)
            else:
                os.remove(recv_zip_path)  # zip 缓存用完即删
            saved = [os.path.join(models_dir, n) for n in names]

        # --- 预览副本:把第一个可预览的模型拷到 output 根,供 Preview3D 连接 ---
        # 深层缓存分区(models/)保持不变;预览副本是额外的一份,命名带 user/task
        # 前缀避免多用户/多任务碰撞。preview_name 是相对 output 根的文件名,
        # 直接连到 ComfyUI 原生 Preview3D 节点即可显示。
        preview_name = ""
        out_root = _output_root()
        if out_root and saved:
            previewable = [p for p in saved
                           if os.path.splitext(p)[1].lower() in _PREVIEWABLE_EXT]
            if previewable:
                src = previewable[0]
                task_tag = os.path.basename(task_dir)
                preview_name = "%s_%s_%s" % (
                    user or "local", task_tag, os.path.basename(src))
                shutil.copy2(src, os.path.join(out_root, preview_name))
                if len(previewable) > 1:
                    log_text += "\n[preview] %d previewable models; previewing first: %s" % (
                        len(previewable), os.path.basename(src))

        return (log_text, "\n".join(saved), preview_name)
    except Exception as e:
        # 非 debug:出错时清掉这次任务目录,避免留垃圾;debug:保留供检查
        if not DEBUG:
            shutil.rmtree(task_dir, ignore_errors=True)
        else:
            log.exception("[debug] node run failed, task dir kept: %s", task_dir)
        return ("[node error] %r" % e, "", "")


class HoudiniRunScript:
    """把一段完整 Python 脚本发到 Server,用 hython 执行,取回产物模型。"""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "script": ("STRING", {"multiline": True, "default": DEFAULT_SCRIPT}),
                "server_url": ("STRING", {"default": DEFAULT_SERVER}),
                "user": ("STRING", {"default": CONFIG["user"]}),
                "timeout": ("INT", {"default": CONFIG["timeout"], "min": 5, "max": 3600}),
            },
            "optional": {
                # 输入文件的本地绝对路径(投喂给脚本)。留空则不带输入。
                "input_file": ("STRING", {"default": ""}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("log", "output_paths", "preview_name")
    FUNCTION = "run"
    CATEGORY = "Houdini"
    OUTPUT_NODE = True

    def run(self, script, server_url, user, timeout, input_file=""):
        return _send_script_job(script, server_url, user, timeout, input_file)


class HoudiniExec:
    """
    口令节点:选一个封装好的口令(command),前端按其头文件(HEADER)动态生成
    参数面板;运行时节点把参数注入命令源码组装成完整脚本,走与脚本节点相同的
    发送/执行链路(MODE_SCRIPT)。服务端无需感知"口令"这一层。

    面板参数由前端 web/command_panel.js 动态创建,序列化进隐藏的 kwargs_json;
    后端只认 command + kwargs_json 两个持久字段,保证 workflow 存档/重载不丢参。
    """

    @classmethod
    def INPUT_TYPES(cls):
        cmds = command_header.list_commands()
        return {
            "required": {
                # command 下拉:列出 commands/ 下所有口令;为空时给个占位避免报错
                "command": (cmds or ["<no commands>"],),
                # kwargs_json:前端动态面板把参数序列化到这里(持久化真相源)。
                # 单行(非 multiline):multiline 会生成 DOM textarea,无法用 type=hidden
                # 关掉;单行 STRING widget 可被前端干净隐藏。
                "kwargs_json": ("STRING", {"default": "{}"}),
                "server_url": ("STRING", {"default": DEFAULT_SERVER}),
                "user": ("STRING", {"default": CONFIG["user"]}),
                "timeout": ("INT", {"default": CONFIG["timeout"], "min": 5, "max": 3600}),
            },
            "optional": {
                "input_file": ("STRING", {"default": ""}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("log", "output_paths", "preview_name")
    FUNCTION = "run"
    CATEGORY = "Houdini"
    OUTPUT_NODE = True

    def run(self, command, kwargs_json, server_url, user, timeout, input_file=""):
        try:
            script = command_header.assemble_script(command, kwargs_json)
        except command_header.CommandError as e:
            return ("[command error] %s" % e, "", "")
        return _send_script_job(script, server_url, user, timeout, input_file)


NODE_CLASS_MAPPINGS = {
    "HoudiniRunScript": HoudiniRunScript,
    "HoudiniExec": HoudiniExec,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "HoudiniRunScript": "Houdini: Run Script",
    "HoudiniExec": "Houdini: Exec Command",
}


# ===========================================================================
# 预设(preset)支持:后端 API + 前端 JS
# ===========================================================================
# presets/ 目录下的每个 .py 是一个预设脚本。前端下拉列出它们,选中后把内容
# 填进 script 编辑框。这一段与核心执行逻辑解耦:即便前端/API 不可用,节点照常
# 手动贴脚本运行。

_PRESETS_DIR = os.path.join(os.path.dirname(__file__), "presets")


def _list_presets():
    """返回排序后的预设名列表(不含 .py 后缀,排除 README/下划线开头)。"""
    if not os.path.isdir(_PRESETS_DIR):
        return []
    names = []
    for fn in os.listdir(_PRESETS_DIR):
        if fn.endswith(".py") and not fn.startswith("_"):
            names.append(fn[:-3])
    return sorted(names)


def _read_preset(name):
    """读取指定预设脚本内容;name 只取 basename 防目录穿越。返回 None 表示不存在。"""
    safe = os.path.basename(name)
    path = os.path.join(_PRESETS_DIR, safe + ".py")
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# [COMFYUI-DEP] 注册 HTTP API 路由。仅在 ComfyUI 环境(PromptServer 可用)时生效;
# 纯本机测试导入本模块时 PromptServer 不存在,静默跳过。
try:
    from aiohttp import web
    from server import PromptServer

    @PromptServer.instance.routes.get("/houdini/presets")
    async def _api_list_presets(request):
        return web.json_response({"presets": _list_presets()})

    @PromptServer.instance.routes.get("/houdini/preset")
    async def _api_get_preset(request):
        name = request.rel_url.query.get("name", "")
        content = _read_preset(name)
        if content is None:
            return web.json_response({"error": "preset not found: %s" % name}, status=404)
        return web.json_response({"name": os.path.basename(name), "content": content})

    # --- 口令(command)相关:前端动态面板靠这两个接口取头文件 ---
    @PromptServer.instance.routes.get("/houdini/commands")
    async def _api_list_commands(request):
        return web.json_response({"commands": command_header.list_commands()})

    @PromptServer.instance.routes.get("/houdini/command")
    async def _api_get_command(request):
        name = request.rel_url.query.get("name", "")
        try:
            header = command_header.read_header(name)
            source = command_header.read_source(name)
        except command_header.CommandError as e:
            return web.json_response({"error": str(e)}, status=404)
        # header 供前端建面板;source 是 raw 全文(HEADER + 函数体),供查看/调试
        return web.json_response({"name": os.path.basename(name),
                                  "header": header, "source": source})
except Exception:
    pass


# 声明前端目录:web/ 下的 .js 会被 ComfyUI 前端自动加载。
WEB_DIRECTORY = "./web"

