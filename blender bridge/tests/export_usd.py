import sys, bpy
exec(open(sys.argv[-1]).read().split("for f in range")[0])
bpy.ops.wm.usd_export(filepath=sys.argv[-1].replace("test_bridge.py", "out/sahne.usda"), export_materials=True, selected_objects_only=False)
bpy.ops.wm.usd_export(filepath=sys.argv[-1].replace("test_bridge.py", "out/sahne.usdz"), export_materials=True)
