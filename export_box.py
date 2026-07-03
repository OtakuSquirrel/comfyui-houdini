import hou

# 输出路径:当前项目目录(Apprentice 不支持 FBX,改用 OBJ)
out_path = "e:/P/ComfyUI-Houdini/box.obj"

# 建一个 geo 容器 + box
geo = hou.node("/obj").createNode("geo", "box_geo")
box = geo.createNode("box", "box1")

# 用 rop_geometry ROP 输出 OBJ
rop = geo.createNode("rop_geometry", "geo_export")
rop.parm("sopoutput").set(out_path)
rop.parm("soppath").set(box.path())

rop.render()

print("OBJ exported to:", out_path)
