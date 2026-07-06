import hou, os

# === 参数 ===
# remesh 把网格重新划分为较均匀的三角网格。注意:这是"重新划分",不是
# 真正的四边形自动重拓扑(裸 Houdini 无可靠的自动四边形重拓扑)。
TARGET_SIZE = 0.05   # 目标边长(越小越密);相对模型尺度调整
ITERATIONS = 3       # 迭代次数,越多越均匀
OUT_NAME = "remeshed.obj"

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
