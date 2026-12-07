# Outfit parts (owner 2026-12-06: "Can I hide parts?" … "ONLY apply to Blender"): DryDock sends each outfit slot as
# its own object; a part hidden in Blender stays out of the view and Blender's renders, but poses sent to DryDock and
# 3D prints always have every part, and the part is still hidden afterwards. A stand-in traveller, no game files.
# Usage: <python with bpy> test/e2e/outfit_parts_blender.py     (prints PASS/FAIL lines, exits 1 on a failure)
import json, os, struct, sys
import bpy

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
arm_data = bpy.data.armatures.new("Zapper")
arm = bpy.data.objects.new("Zapper", arm_data)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
b = arm_data.edit_bones.new("spine_01")
b.head, b.tail = (0, 0, 0), (0, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")


def piece(name, x0, y0, z0, x1, y1, z1):
    bm = __import__("bmesh").new()
    __import__("bmesh").ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x = x0 if v.co.x < 0 else x1
        v.co.y = y0 if v.co.y < 0 else y1
        v.co.z = z0 if v.co.z < 0 else z1
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o.parent = arm
    o.vertex_groups.new(name="spine_01").add(list(range(len(me.vertices))), 1.0, "REPLACE")
    o.modifiers.new("Armature", "ARMATURE").object = arm
    return o


torso = piece("Zapper Torso", -.25, -.12, .9, .25, .12, 1.6)
legs = piece("Zapper Legs", -.2, -.1, 0, .2, .1, .9)
bag = piece("Zapper Backpack", -.2, .12, 1.0, .2, .35, 1.5)
live.setup_traveller(bpy.context, arm, [torso, legs, bag], "Zapper")
ok("each object is a part of the outfit, in the outfit's order",
   [p for p, _ in live.traveller_pieces(arm)] == ["Torso", "Legs", "Backpack"] and bag["harmonious_piece"] == "Backpack")

bpy.ops.harmonious.piece(piece="Backpack")
ok("hiding the backpack hides it in the view and Blender's renders, nothing else",
   bag.hide_get() and bag.hide_render and not torso.hide_get() and not legs.hide_render)

data = live.posed_glb(bpy.context, arm)
n = struct.unpack("<I", data[12:16])[0]
sent = {m["name"] for m in json.loads(data[20:20 + n])["meshes"]}
ok("the pose sent to DryDock still has the backpack", any("Backpack" in s for s in sent) and any("Torso" in s for s in sent))
ok("…and the backpack is still hidden in Blender afterwards", bag.hide_get() and bag.hide_render)

mesh, _info = None, None
try:
    out = live.make_print_mesh(bpy.context, arm, 54, False, 0, "QUICK")
    mesh = out[0] if isinstance(out, tuple) else out
except Exception as error:
    print("   print:", error)
top = None
if mesh is not None:
    zs = [v.co.z for v in mesh.vertices]
    ys = [v.co.y for v in mesh.vertices]
    top = (max(ys) - min(ys)) / (max(zs) - min(zs))   # the backpack makes the figure deeper front to back
ok("a 3D print still has the backpack", top is not None and top > 0.25)
ok("…and the backpack is still hidden in Blender afterwards", bag.hide_get() and bag.hide_render)

bpy.ops.harmonious.piece(piece="")
ok("Show every part brings it back", not bag.hide_get() and not bag.hide_render)

print("ALL PASS" if not fails else "FAILED: " + "; ".join(fails), flush=True)
os._exit(1 if fails else 0)   # the add-on's link thread would keep Python running
