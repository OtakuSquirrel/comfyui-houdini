# commands/ —— 口令(封装好的功能)

这个目录下每个 `.py` 是一个**口令**(command):一个已测试、封装好的 Houdini 功能。
"Houdini: Exec Command" 节点(`HoudiniExec`)会列出这里的口令,选中后**按头文件
(HEADER)动态生成参数面板**,运行时把参数注入脚本、走与脚本节点相同的执行链路。

与 [`../presets/`](../presets) 的区别:
- `presets/` 是给**脚本节点**用的"脚本模板",选中后把整段代码填进编辑框,手动改。
- `commands/` 是给**口令节点**用的"带参数声明的功能",用户只填参数,不看代码。

## 一个口令的结构

```python
HEADER = {                              # 必须是纯字面量(见下方约束)
    "label": "Poly Reduce 减面",         # 面板标题(可选,缺省用文件名)
    "description": "把网格减面到指定百分比。",  # 说明(可选)
    "params": {
        "percentage": {"type": "float", "default": 50.0,
                       "min": 0.1, "max": 100.0, "label": "保留百分比"},
        "out_name":   {"type": "string", "default": "reduced.obj"},
    },
}

import hou, os

# 固定写法:HEADER 默认值 + 节点注入的 PARAMS 覆盖。
# 有 PARAMS(节点执行)用用户参数;无 PARAMS(手动 hython 跑)用默认值 —— 都能跑。
_P = {k: v["default"] for k, v in HEADER["params"].items()}
_P.update(globals().get("PARAMS", {}))
PERCENTAGE = _P["percentage"]
OUT_NAME = _P["out_name"]

# ... 用 os.environ["HOU_INPUT_DIR"] / ["HOU_OUTPUT_DIR"] 读写,print 作日志 ...
```

## 参数类型(HEADER["params"][name]["type"])

| type | 面板控件 | 额外字段 | 说明 |
|---|---|---|---|
| `int` | 数字框 | `min` / `max`(可选) | 整数,超范围会被裁剪 |
| `float` | 数字框 | `min` / `max`(可选) | 浮点,超范围会被裁剪 |
| `string` | 文本框 | —— | 字符串 |
| `bool` | 开关 | —— | 布尔 |
| `enum` | 下拉框 | `options`(必填,非空列表) | 值必须在 options 内 |

每个参数都可加 `"label"`(面板显示名,缺省用参数名)和 `"default"`(默认值)。

> 需要**矢量**(如切割方向 xyz)时,目前用 `enum` 选轴向、在脚本里映射成向量
> (见 [`clip.py`](clip.py))。矢量类型是未来扩展项。

## 约束与约定

1. **HEADER 必须是纯字面量**:能被 `ast.literal_eval` 解析——只含字符串/数字/布尔/
   列表/字典字面量,**不能有变量、函数调用、表达式**。因为节点侧在没有 Houdini 的
   ComfyUI 进程里**静态**读取 HEADER(不执行代码、不 import hou),这样才安全。
2. **函数体照常写 Python**:HEADER 之后的代码不受此限制,`import hou` 随意。
3. **读 `PARAMS` 全局拿参数**:节点发送前会在源码最前面注入 `PARAMS = {...}`。用上面
   的固定写法(`_P = 默认; _P.update(PARAMS)`)保证有无 PARAMS 都能跑。
4. **文件名即口令名**:`polyreduce.py` → 口令 `polyreduce`。`_` 开头或 `README` 忽略。
5. **输入/输出**:从 `HOU_INPUT_DIR` 读、往 `HOU_OUTPUT_DIR` 写、`print` 作为 log 回传
   (与脚本节点契约相同,见 [`../protocol.py`](../protocol.py))。

## 参数如何流转(数据流)

```
前端面板(按 HEADER 生成) --序列化--> kwargs_json(节点隐藏字段,持久化真相源)
        │
   节点 run(): command_header.assemble_script()
        │  读 command 源码 + 校验/转换 kwargs + 拼 "PARAMS = {...}\n" 到最前面
        ▼
   完整 Python 脚本 --MODE_SCRIPT--> Server --> hython 执行 --> 产物回传
```

服务端完全不感知"口令"这一层——它收到的永远是一段完整脚本。
