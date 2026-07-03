"""
ComfyUI 插件:Houdini 桥接节点(模式2 —— 完整 Python 脚本)

设计原则:节点只是一个"壳",负责打包请求、发给 ServerRouter、接收产物。
不含任何 Houdini 逻辑。

文件收发(对应设计里的 6 个环节,本文件负责 1 / 2 / 6):
  1. 输入:用户指定一个本地绝对路径的文件(可选)。
  2. 本机打包缓存:把输入文件打成 zip 落盘到缓存目录,再随请求二进制直传。
  6. 回传落盘:服务端产物 zip 回传后,落盘到缓存目录并解包出模型文件(模型保留,
     zip 缓存用完即删)。

解耦说明:
  - 与 ServerRouter 通信只用 urllib(标准库)+ 本目录的 protocol.py 契约,
    不 import 服务端代码。
  - 唯一的 ComfyUI 依赖是 `folder_paths`(定位缓存目录),已用 try/except 包住
    并标注 [COMFYUI-DEP];迁移到别的宿主时只需换这一处。
"""

import os
import shutil
import tempfile
import time
import urllib.request

# 同目录下的通信契约 + 节点侧配置。
# 兼容"作为包加载"(ComfyUI)和"作为脚本直接跑"(本地测试)两种情形。
try:
    from . import protocol
    from .node_config import CONFIG
except ImportError:
    import protocol
    from node_config import CONFIG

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


class HoudiniRunScript:
    """把一段完整 Python 脚本发到 ServerRouter,用 hython 执行,取回产物模型。"""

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

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("log", "output_paths")
    FUNCTION = "run"
    CATEGORY = "Houdini"
    OUTPUT_NODE = True

    def run(self, script, server_url, user, timeout, input_file=""):
        # 每次任务一个独立缓存子目录:<cache_root>/<user>/<时间戳_随机>/
        stamp = time.strftime("%Y%m%d_%H%M%S")
        base = os.path.join(_cache_root(), user or "local")
        os.makedirs(base, exist_ok=True)
        task_dir = tempfile.mkdtemp(prefix="%s_" % stamp, dir=base)

        try:
            # --- 1 & 2:准备输入,打成 zip 缓存(落盘)---
            input_names = []
            input_zip = b""
            if input_file.strip():
                if not os.path.isfile(input_file):
                    return ("[error] input_file not found: %s" % input_file, "")
                # 把输入文件收进一个 staging 目录再打包
                stage = os.path.join(task_dir, "_send")
                os.makedirs(stage, exist_ok=True)
                shutil.copy2(input_file, os.path.join(stage, os.path.basename(input_file)))
                send_zip_path = os.path.join(task_dir, "_send.zip")
                input_names = protocol.zip_files_to_path(stage, None, send_zip_path)
                with open(send_zip_path, "rb") as f:
                    input_zip = f.read()
                # zip 缓存用完即删(内容已在内存待发)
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
                return ("[request failed] %r" % e, "")

            log = resp_meta.get("log", "")
            if not resp_meta.get("ok"):
                return ("[error] %s\n%s" % (resp_meta.get("error", ""), log), "")

            # --- 6:产物 zip 落盘缓存,解包出模型(模型保留,zip 用完即删)---
            models_dir = os.path.join(task_dir, "models")
            saved = []
            if resp_zip:
                recv_zip_path = os.path.join(task_dir, "_recv.zip")
                with open(recv_zip_path, "wb") as f:
                    f.write(resp_zip)
                names = protocol.unzip_path_to_dir(recv_zip_path, models_dir)
                os.remove(recv_zip_path)  # zip 缓存用完即删
                saved = [os.path.join(models_dir, n) for n in names]

            return (log, "\n".join(saved))
        except Exception as e:
            # 出错时清掉这次任务目录,避免留垃圾
            shutil.rmtree(task_dir, ignore_errors=True)
            return ("[node error] %r" % e, "")


NODE_CLASS_MAPPINGS = {
    "HoudiniRunScript": HoudiniRunScript,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "HoudiniRunScript": "Houdini: Run Script",
}
