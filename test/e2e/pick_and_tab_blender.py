# Picking at a joint and Tab on a traveller (owner 2026-12-06, a player: "the selector does NOT like elbows", "if you
# hit tab, it resets the pose"). A stand-in arm (upper arm and forearm, skin shared at the elbow); no game files.
# Usage: <python with bpy> test/e2e/pick_and_tab_blender.py     (PASS/FAIL lines, exit 1 on a failure)
import os, sys
import bpy, mathutils

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "desktop", "addon"))
import harmonious_live_link as live

fails = []


def ok(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond:
        fails.append(name)


live.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
arm = bpy.data.objects.new("Zapper", bpy.data.armatures.new("Zapper"))
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
up = arm.data.edit_bones.new("r_arm_Shoulder"); up.head, up.tail = (0, 0, 1), (1, 0, 1)
fore = arm.data.edit_bones.new("r_arm_Elbow"); fore.head, fore.tail = (1, 0, 1), (2, 0, 1); fore.parent = up
bpy.ops.object.mode_set(mode="OBJECT")
xs = [0, 0.5, 0.9, 1.1, 1.5, 2]
verts = [(x, 0, z) for x in xs for z in (0.9, 1.1)]
faces = [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(len(xs) - 1)]
body = bpy.data.objects.new("ZapperBody", bpy.data.meshes.new("ZapperBody"))
body.data.from_pydata(verts, [], faces)
bpy.context.scene.collection.objects.link(body)
body.parent = arm
gu, gf = body.vertex_groups.new(name="r_arm_Shoulder"), body.vertex_groups.new(name="r_arm_Elbow")
for i, (x, _, _) in enumerate(verts):
    wu = 1.0 if x < 0.9 else 0.5 if x <= 1.1 else 0.0
    if wu:
        gu.add([i], wu, "REPLACE")
    if wu < 1:
        gf.add([i], 1 - wu, "REPLACE")
body.modifiers.new("Armature", "ARMATURE").object = arm
arm["harmonious_traveller"] = "Zapper"
bpy.context.view_layer.update()

hit = lambda x: live.pick_ray(bpy.context, arm, mathutils.Vector((x, -5, 1.0)), mathutils.Vector((0, 1, 0)))
ok("a click on the upper arm picks the upper arm", hit(0.4) == "r_arm_Shoulder")
ok("a click on the elbow picks the forearm, which bends there", hit(1.0) == "r_arm_Elbow")
ok("a click on the forearm picks the forearm", hit(1.6) == "r_arm_Elbow")

# Tab on a traveller: Pose Mode <-> Object Mode, never the skeleton's Edit Mode
bpy.ops.harmonious.pose_mode(mode="POSE")
arm.pose.bones["r_arm_Elbow"].rotation_quaternion = mathutils.Quaternion((0, 0, 1), 1.0)
ok("Pose Mode to start", bpy.context.mode == "POSE")
ok("Tab is taken on a traveller", live.HARMONIOUS_OT_tab.poll(bpy.context))
bpy.ops.harmonious.tab()
ok("Tab in Pose Mode goes to Object Mode, not Edit Mode", bpy.context.mode == "OBJECT")
bpy.ops.harmonious.tab()
ok("Tab again goes back to Pose Mode", bpy.context.mode == "POSE" and bpy.context.active_object == arm)
ok("the pose is still there", abs(arm.pose.bones["r_arm_Elbow"].rotation_quaternion.angle - 1.0) < 1e-4)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.context.view_layer.objects.active = body
ok("Tab on the traveller's body goes to Pose Mode too", live.HARMONIOUS_OT_tab.poll(bpy.context) and bpy.ops.harmonious.tab() == {"FINISHED"} and bpy.context.mode == "POSE")
bpy.ops.object.mode_set(mode="OBJECT")
cube = bpy.data.objects.new("Cube", bpy.data.meshes.new("Cube")); bpy.context.scene.collection.objects.link(cube)
bpy.context.view_layer.objects.active = cube
ok("anything else keeps Blender's own Tab", not live.HARMONIOUS_OT_tab.poll(bpy.context))
kms = [kmi for km, kmi in live._KEYMAPS if kmi.idname == "harmonious.tab"]
ok("Tab is in the Pose and Object Mode keymaps", len(kms) == 2 or bpy.context.window_manager.keyconfigs.addon is None)

live.unregister()
print("ALL PASS" if not fails else "FAILED: %d" % len(fails))
sys.exit(1 if fails else 0)
