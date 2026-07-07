HEADER = {
    "label": "Clip 平面切割",
    "description": "用一个轴向平面把模型切掉一半。",
    "params": {
        "axis": {"type": "enum", "default": "x", "options": ["x", "y", "z"],
                 "label": "切割轴向"},
        "dist": {"type": "float", "default": 0.0, "min": -1e6, "max": 1e6,
                 "label": "平面到原点距离(0=过原点)"},
        "keep_side": {"type": "int", "default": 0, "min": 0, "max": 1,
                      "label": "保留哪一侧(0/1)"},
        "center_first": {"type": "bool", "default": True,
                         "label": "先把包围盒中心移到原点"},
        "out_name": {"type": "string", "default": "clipped.obj", "label": "输出文件名"},
    },
}

import hou, os

_P = {k: v["default"] for k, v in HEADER["params"].items()}
_P.update(globals().get("PARAMS", {}))
# 轴向 -> 切割平面法线
_AXIS_DIR = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}
DIR = _AXIS_DIR[_P["axis"]]
DIST = _P["dist"]
KEEP = _P["keep_side"]
CENTER_FIRST = _P["center_first"]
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

upstream = file_in
if CENTER_FIRST:
    # 把几何中心移到原点(模型不在原点时切割更可靠)
    center = geo.createNode("xform", "center")
    center.setFirstInput(file_in)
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
