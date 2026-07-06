import hou, os

# === 参数 ===
SIZE = 1.0          # box 边长
OUT_NAME = "box.obj"

# === 执行 ===
out_dir = os.environ["HOU_OUTPUT_DIR"]
out_path = os.path.join(out_dir, OUT_NAME)

geo = hou.node("/obj").createNode("geo", "box_geo")
box = geo.createNode("box", "box1")
box.parmTuple("size").set((SIZE, SIZE, SIZE))

rop = geo.createNode("rop_geometry", "export")
rop.setFirstInput(box)
rop.parm("soppath").set(box.path())
rop.parm("sopoutput").set(out_path)
rop.render()

print("exported:", out_path)
