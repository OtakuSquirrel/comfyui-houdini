# ComfyUI-Houdini

生产场景：
本地 ComfyUI 发出请求 → 服务端(ServerRouter)用 Houdini(hython)执行脚本 → 回传产物。
开发场景：
本地 ComfyUI 发出请求 → 本机运行的python监听器收到并执行脚本，写入本机 → 回传产物。

## 仓库结构

```
ComfyUI-Houdini/                                  ← 仓库根
├── ServerRouter/                                 ← 【服务端】部署在跑 Houdini 的机器上
│   ├── server.py            HTTP 服务(POST /run, GET /health)
│   ├── hython_runner.py     调 hython 执行脚本、进出工作目录
│   ├── protocol.py          通信契约(与节点侧共享同一份定义)
│   ├── config.py            配置加载(env > config.json > 默认)
│   ├── config.example.json  配置模板 —— 复制为 config.json 使用
│   └── SKILL_houdini_scripting.md  写 Houdini 脚本的约定
│
├── nodes/comfyui-houdini/
│   ├── __init__.py          壳节点 "Houdini: Run Script"
│   ├── protocol.py          通信契约(与服务端保持一致)
│   ├── node_config.py       节点侧配置加载
│   ├── config.example.json  配置模板 —— 复制为 config.json 使用
│   └── pyproject.toml       ComfyUI Manager / Registry 元数据
│
└── ComfyUI/                                       ← 官方源码,【不进版本库】
    └── custom_nodes/comfyui-houdini  →  junction 指向 ../../nodes/comfyui-houdini
```

> **为什么节点源码放 `nodes/` 而不是直接放 `custom_nodes/`?**
> ComfyUI 官方的 `.gitignore` 忽略了整个 `custom_nodes/`,源码放那里 git 无法干净追踪。
> 所以真身放仓库根 `nodes/`,再用一个 **junction(目录联接)** 让 ComfyUI 照常加载。
> junction 本身不进版本库,克隆后按下面的命令重建即可。

## 本机开发:重建 junction

克隆仓库、或在新机器上开发时,建立联接(PowerShell,普通权限即可):

```powershell
New-Item -ItemType Junction `
  -Path   "<ComfyUI>\custom_nodes\comfyui-houdini" `
  -Target "<仓库根>\nodes\comfyui-houdini"
```

本机当前已建好,指向 `E:\P\ComfyUI-Houdini\nodes\comfyui-houdini`。

Junction 移除方式
方式1:PowerShell(推荐,语义明确)

```powershell
powershell -NoProfile -Command "Remove-Item 'E:\P\ComfyUI-Houdini\ComfyUI\custom_nodes\comfyui-houdini' -Recurse -Force"
```

方式2:cmd 的 rmdir(专门删目录联接的老办法)

```powershell
cmd //c "rmdir E:\P\ComfyUI-Houdini\ComfyUI\custom_nodes\comfyui-houdini"
```

方式3:git bash 里 rm(它把 junction 当普通目录项)

```
rm -r "e:/P/ComfyUI-Houdini/ComfyUI/custom_nodes/comfyui-houdini"
```

## Distribute

两端分别拷贝,互不依赖对方的代码,只共享 `protocol.py` 契约。

**节点侧(ComfyUI 机器):**
1. 把 `nodes/comfyui-houdini/` 整个文件夹拷进对方的 `ComfyUI/custom_nodes/`
   (给最终用户分发时直接拷贝即可,无需 junction;junction 只是本仓库开发期的便利)。
2. `cp config.example.json config.json`,把 `server_url` 改成服务端地址。
3. 重启 ComfyUI,画布右键搜 "Houdini: Run Script"。

**服务端(Houdini 机器):**
1. 拷贝 `ServerRouter/` 整个目录。
2. `cp config.example.json config.json`,把 `hython_exe` 改成该机器的 hython 路径
   (Linux 形如 `/opt/hfs21.0.729/bin/hython`)。
3. `python server.py` 启动(仅标准库,无需 pip 安装)。

## 传输与文件收发

节点与服务端之间是 HTTP(`POST /run`),但 body 不是纯 JSON,而是分帧二进制:

```
[ 8 字节 ][ meta JSON ][ zip 原始字节 ]
  meta长度   元信息文本    文件打包(不做 base64)
```

meta 装结构化信息(`user`/`mode`/`script`、以及响应的 `ok`/`log`/`error`/文件名清单),
文件本身打进 zip 以二进制直传。分帧/打包的编解码函数都在 `protocol.py`,两端共享同一份。

文件在一次请求里的落点:

| 环节 | 位置 |
|------|------|
| 输入 | 用户指定的本地绝对路径(节点侧) |
| 发送前打包 | 节点侧缓存目录下的 `_send.zip`,读出即删 |
| 服务端接收/解包 | `<work_root>/<user>/task_<随机>/input/` |
| 脚本产出 | 同任务目录的 `output/`(由环境变量 `HOU_OUTPUT_DIR` 指向) |
| 服务端回传打包 | 同任务目录的 `_outputs.zip`,随任务目录删除 |
| 节点收回/解包 | 缓存目录 `<cache>/<user>/<task>/models/`,模型保留,zip 删除 |

服务端任务目录一次请求消费一份,跑完整个删除。节点侧只保留解包出的模型文件。

## 配置一览

| | 服务端 config.json | 节点侧 config.json |
|---|---|---|
| 关键项 | `hython_exe` / `host` / `port` / `run_timeout` / `work_root` | `server_url` / `user` / `timeout` / `cache_dir` |
| 读取优先级 | 环境变量 > config.json > 内置默认 | 同左 |

`work_root` 留空用系统临时目录;`cache_dir` 留空用 ComfyUI 的 `output/houdini` 子目录。
`config.json` 是每台机器专属的,不进版本库;仓库只带 `config.example.json`。

## 本机测试(单机跑通)

```bash
# 1. 起服务
cd ServerRouter && cp config.example.json config.json   # 首次
python server.py

# 2. 启 ComfyUI,加 "Houdini: Run Script" 节点,填脚本运行
```

## 当前状态 / 未做

- ✅ 模式2 完整 Python 脚本:端到端跑通(输入文件 → zip 传输 → hython 执行 → 产物 zip 回传解包)。
- ⬜ 模式1 精简口令、模式3 Agentic:协议已占位,未实现。
- ⬜ 3D 预览:节点输出模型文件的绝对路径;与 ComfyUI 原生 `Preview3D` 节点的路径对接尚未验证。
- ⬜ 鉴权:`/run` 当前无校验,勿直接暴露公网。
- ⬜ hython 进程池 / 多用户并发:现为每请求现起现停。
