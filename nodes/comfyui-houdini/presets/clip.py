import hou, os

# === 参数 ===
DIR = (1, 0, 0)     # 切割平面法线:(1,0,0)左右 / (0,1,0)上下 / (0,0,1)前后
DIST = 0.0          # 平面到原点距离(0 = 过原点从中间切)
KEEP = 0            # 保留哪一侧:0 或 1
CENTER_FIRST = True  # 先把模型包围盒中心移到原点再切(模型不在原点时更可靠)
OUT_NAME = "clipped.obj"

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

upstream = file_in
if CENTER_FIRST:
    # 用 xform 的 "Move Centroid to Origin" 相关做法:此处用 match size / center
    center = geo.createNode("xform", "center")
    center.setFirstInput(file_in)
    # 把几何中心移到原点
    bbox = file_in.geometry().boundingBox()
    c = bbox.center()
    center.parmTuple("t").set((-c[0], -c[1], -c[2]))
    upstream = center

clip = geo.createNode("clip", "clip_half")
clip.setFirstInput(upstream)
clip.parmTuple("dir").set(DIR)
clip.parm("dist").set(DIST)
clip.parm("clipop").set(KEEP)

out_path = os.path.join(out_dir, OUT_NAME)
rop = geo.createNode("rop_geometry", "export")
rop.setFirstInput(clip)
rop.parm("soppath").set(clip.path())
rop.parm("sopoutput").set(out_path)
rop.render()

print("exported:", out_path)
