"""
ServerRouter <-> ComfyUI 之间的通信协议。

这个文件是"契约的唯一真相来源"。服务端和 ComfyUI 节点都只依赖这里的常量和
收发函数,不互相 import 对方的代码 —— 保证未来把这套东西迁移到别的软件时,
只需要照着这份契约重新实现一端即可。

============================================================================
传输格式:分帧 body(meta JSON + zip 二进制),不做 base64
============================================================================

一次 HTTP body 的字节布局:

    [ 8 字节 ][ meta JSON  ][ zip 原始字节 ]
      ^^^^^      ^^^^^^^^      ^^^^^^^^^^^^
      meta长度   UTF-8 文本    文件打包(可为空,长度 0)
      (大端)

- 前 8 字节:一个大端无符号整数,表示紧随其后的 meta JSON 的字节长度。
- meta JSON:装"结构化元信息",不装文件本身。
- zip 字节:把所有文件打进一个 zip 的原始字节(不 base64,避免 ~33% 膨胀)。
  body 剩余部分(meta 之后)全部就是 zip。

之所以自己做长度前缀分帧,而不用 multipart:Python 3.13 已移除 cgi 模块,
标准库解析 multipart 很痛苦;长度前缀用标准库几行即可可靠收发。

----------------------------------------------------------------------------
请求 meta JSON:
{
    "user":   "<string>",        # 用户标识,当前仅用于日志/任务目录分区
    "mode":   "script",          # 运行模式,见下方 MODE_*
    "script": "<python source>", # 模式2:完整 Python 脚本源码
    "params": { ... },           # 预留:模式1 结构化参数,本期不用
    "input_names": ["mesh.obj"], # zip 里输入文件的名字清单(可空)
}
请求 zip:装 input_names 里列出的输入文件(可为空 zip)。

响应 meta JSON:
{
    "ok":    true/false,
    "log":   "<stdout + stderr 合并文本>",
    "error": "<失败原因,ok=true 时为空>",
    "output_names": ["result.obj"], # zip 里产物文件的名字清单
}
响应 zip:装脚本产出目录里的所有文件。

============================================================================
脚本运行契约(服务端注入的环境变量)
============================================================================

    HOU_JOB_DIR     本次任务的根目录
    HOU_INPUT_DIR   输入文件所在目录
    HOU_OUTPUT_DIR  产出目录 —— 脚本把结果写到这里,服务端会打包回传

脚本约定:从 HOU_INPUT_DIR 读、往 HOU_OUTPUT_DIR 写、print 作为 log 回传。
详见配套的 skill / rule 文档。
"""

import io
import json
import os
import struct
import zipfile

# ---- 运行模式 ----
MODE_COMMAND = "command"   # 模式1 精简口令(预留,本期未实现)
MODE_SCRIPT = "script"     # 模式2 完整 Python 脚本(本期实现)
MODE_AGENTIC = "agentic"   # 模式3 Agentic 生成(预留)

# ---- 注入给 hython 脚本的环境变量名 ----
ENV_JOB_DIR = "HOU_JOB_DIR"
ENV_INPUT_DIR = "HOU_INPUT_DIR"
ENV_OUTPUT_DIR = "HOU_OUTPUT_DIR"

# ---- 目录约定 ----
INPUT_DIRNAME = "input"
OUTPUT_DIRNAME = "output"

# ---- HTTP ----
ENDPOINT_RUN = "/run"
ENDPOINT_HEALTH = "/health"

# ---- 分帧 ----
_META_LEN_STRUCT = ">Q"          # 大端 unsigned long long (8 字节)
_META_LEN_SIZE = 8


# ===========================================================================
# 帧的编解码:meta(dict) + zip(bytes) <-> body(bytes)
# ===========================================================================

def encode_frame(meta, zip_bytes):
    """把 meta(dict) 和 zip 原始字节打包成一个 body 字节串。"""
    meta_bytes = json.dumps(meta).encode("utf-8")
    return struct.pack(_META_LEN_STRUCT, len(meta_bytes)) + meta_bytes + (zip_bytes or b"")


def decode_frame(body):
    """把 body 字节串拆回 (meta dict, zip 原始字节)。"""
    if len(body) < _META_LEN_SIZE:
        raise ValueError("frame too short")
    (meta_len,) = struct.unpack(_META_LEN_STRUCT, body[:_META_LEN_SIZE])
    meta_start = _META_LEN_SIZE
    meta_end = meta_start + meta_len
    meta = json.loads(body[meta_start:meta_end].decode("utf-8"))
    zip_bytes = body[meta_end:]
    return meta, zip_bytes


# ===========================================================================
# zip 落盘缓存:目录 <-> zip 文件
# ===========================================================================

def zip_files_to_path(src_dir, names, zip_path):
    """
    把 src_dir 下 names 列出的文件打进 zip_path(落盘)。
    names 为 None 时打包 src_dir 下所有文件(不递归子目录)。
    返回实际打进 zip 的文件名列表。
    """
    if names is None:
        names = [n for n in sorted(os.listdir(src_dir))
                 if os.path.isfile(os.path.join(src_dir, n))]
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in names:
            base = os.path.basename(name)  # 防目录穿越
            full = os.path.join(src_dir, base)
            if os.path.isfile(full):
                zf.write(full, arcname=base)
    return [os.path.basename(n) for n in names]


def unzip_path_to_dir(zip_path, dst_dir):
    """把 zip_path 解包到 dst_dir。返回解出的文件名列表。"""
    os.makedirs(dst_dir, exist_ok=True)
    extracted = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = os.path.basename(info.filename)  # 防目录穿越
            if not name:
                continue
            with zf.open(info) as src, open(os.path.join(dst_dir, name), "wb") as dst:
                dst.write(src.read())
            extracted.append(name)
    return extracted


def zip_bytes_from_dir(src_dir, names=None):
    """把目录打成 zip,返回内存字节(用于不落盘的小场景/测试)。"""
    buf = io.BytesIO()
    if names is None:
        names = [n for n in sorted(os.listdir(src_dir))
                 if os.path.isfile(os.path.join(src_dir, n))]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in names:
            base = os.path.basename(name)
            full = os.path.join(src_dir, base)
            if os.path.isfile(full):
                zf.write(full, arcname=base)
    return buf.getvalue()
