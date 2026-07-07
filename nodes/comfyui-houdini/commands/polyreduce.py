HEADER = {
    "label": "Poly Reduce 减面",
    "description": "把输入网格减面到指定百分比。",
    "params": {
        "percentage": {"type": "float", "default": 50.0, "min": 0.1, "max": 100.0,
                       "label": "保留百分比(50=减到一半)"},
        "out_name": {"type": "string", "default": "reduced.obj", "label": "输出文件名"},
    },
}

import hou, os

# 参数:HEADER 默认值 + 节点注入的 PARAMS 覆盖(无 PARAMS 时可独立 hython 运行)
_P = {k: v["default"] for k, v in HEADER["params"].items()}
_P.update(globals().get("PARAMS", {}))
PERCENTAGE = _P["percentage"]
OUT_NAME = _P["out_name"]

MESH_EXT = (".obj", ".fbx", ".stl", ".ply", ".gltf", ".glb", ".bgeo", ".abc")

# === 执行 ===
in_dir = os.environ["HOU_INPUT_DIR"]
out_dir = os.environ["HOU_OUTPUT_DIR"]

cands = [f for f in sorted(os.listdir(in_dir)) if f.lower().endswith(MESH_EXT)]
if not cands:
    raise RuntimeError("no mesh in input dir: %s" % os.listdir(in_dir))
src = os.path.join(in_dir, cands[0])
print("loading:", src)

geo = hou.node("/obj").createNode("geo", "work")
file_in = geo.createNode("file", "load")
file_in.parm("file").set(src)

# polyreduce 在 H21 是带版本命名空间的算子
reduce = geo.createNode("polyreduce::2.0", "reduce")
reduce.setFirstInput(file_in)
reduce.parm("percentage").set(PERCENTAGE)

out_path = os.path.join(out_dir, OUT_NAME)
rop = geo.createNode("rop_geometry", "export")
rop.setFirstInput(reduce)
rop.parm("soppath").set(reduce.path())
rop.parm("sopoutput").set(out_path)
rop.render()

print("exported:", out_path)
