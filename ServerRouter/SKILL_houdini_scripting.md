# 编写 Houdini 脚本的规则(模式2:完整 Python 脚本)

本文件是给"人 + AI(模式3 Agentic)"共用的一套约定。凡是要通过 ServerRouter
在 hython 里执行的脚本,都应遵守这里的契约,脚本才能正确拿到输入、交出产物。

## 运行环境

- 脚本在 **hython**(Houdini 的 Python)里执行,`import hou` 可用。
- 每次请求是**一次性、匿名**的:独立进程、独立临时工作目录,跑完即销毁。
  不要假设上一次运行留下的任何状态。
- 脚本被当作一个真实 `.py` 文件执行(不是 stdin),`__file__` 可用。

## 服务端注入的环境变量(唯一的输入/输出通道)

| 变量 | 含义 |
|------|------|
| `HOU_JOB_DIR` | 本次任务根目录 |
| `HOU_INPUT_DIR` | 输入文件所在目录 |
| `HOU_OUTPUT_DIR` | **产物目录 —— 结果必须写到这里**,服务端只回读这个目录 |

## 硬性约定

1. **读输入**:从 `os.environ["HOU_INPUT_DIR"]` 取文件,不要写死绝对路径。
2. **写产物**:所有结果写进 `os.environ["HOU_OUTPUT_DIR"]`。写到别处不会被回传。
3. **日志**:用 `print(...)`。stdout+stderr 会作为 `log` 回传。
4. **Apprentice 限制**:非商业版 Houdini 不支持 FBX 等格式,几何导出优先用 **OBJ**
   (`rop_geometry` ROP)。
5. **不要 `hou.exit()`**,让进程自然结束。
6. **失败即抛异常**:非零退出码会被服务端标记为失败,异常栈会进日志。

## 最小模板

```python
import hou, os

in_dir = os.environ["HOU_INPUT_DIR"]
out_dir = os.environ["HOU_OUTPUT_DIR"]

# ... 用 hou 搭建/加载/处理 ...

out_path = os.path.join(out_dir, "result.obj")
# ... 导出到 out_path ...
print("exported:", out_path)
```

## 示例:读入一个 OBJ,减面后导出

```python
import hou, os

in_dir = os.environ["HOU_INPUT_DIR"]
out_dir = os.environ["HOU_OUTPUT_DIR"]
src = os.path.join(in_dir, "mesh.obj")

geo = hou.node("/obj").createNode("geo", "work")
file_in = geo.createNode("file", "load")
file_in.parm("file").set(src)

reduce = geo.createNode("polyreduce::2.0", "reduce")
reduce.setFirstInput(file_in)
reduce.parm("percentage").set(50)  # 减到 50%

rop = geo.createNode("rop_geometry", "out")
rop.parm("soppath").set(reduce.path())
rop.parm("sopoutput").set(os.path.join(out_dir, "reduced.obj"))
rop.render()

print("done")
```
