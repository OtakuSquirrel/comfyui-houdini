HEADER = {
    "label": "Remesh 重划分网格",
    "description": "把网格重新划分为较均匀的三角网格(非四边形重拓扑)。",
    "params": {
        "target_size": {"type": "float", "default": 0.05, "min": 0.0001, "max": 1000.0,
                        "label": "目标边长(越小越密)"},
        "iterations": {"type": "int", "default": 3, "min": 1, "max": 20,
                       "label": "迭代次数"},
        "out_name": {"type": "string", "default": "remeshed.obj", "label": "输出文件名"},
    },
}

import hou, os

_P = {k: v["default"] for k, v in HEADER["params"].items()}
_P.update(globals().get("PARAMS", {}))
TARGET_SIZE = _P["target_size"]
ITERATIONS = _P["iterations"]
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

remesh = geo.createNode("remesh", "remesh")
remesh.setFirstInput(file_in)
# remesh 的目标尺寸参数名为 sizing / targetsize,按版本兜底设置
for pname in ("targetsize", "sizing", "edgelength"):
    p = remesh.parm(pname)
    if p is not None:
        p.set(TARGET_SIZE)
        break
it = remesh.parm("iterations")
if it is not None:
    it.set(ITERATIONS)

out_path = os.path.join(out_dir, OUT_NAME)
rop = geo.createNode("rop_geometry", "export")
rop.setFirstInput(remesh)
rop.parm("soppath").set(remesh.path())
rop.parm("sopoutput").set(out_path)
rop.render()

print("exported:", out_path)
