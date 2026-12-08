# A traveller .glb dragged into Blender (owner 2026-12-06: a player dragged DryDock's .glb in and every bone wore a
# sphere): the LiveLink add-on sets it up as Import my traveller would, and leaves other armatures alone.
# A stand-in traveller (the real skeleton's top joint names, a skinned body) is exported and imported with the
# glTF importer's own defaults, as a drag does; no game files needed.
# Usage: <python with bpy> test/e2e/dragged_traveller_blender.py <scratch folder>   (PASS/FAIL lines, exit 1 on a failure)
import os, sys
import bpy

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "desktop", "addon"))
import harmonious_live_link as live

scratch = sys.argv[-1] if len(sys.argv) > 1 and os.path.isdir(sys.argv[-1]) else "/tmp"
fails = []


def ok(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond:
        fails.append(name)


def clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)


def make(name, bones):
    arm = bpy.data.objects.new(name, bpy.data.armatures.new(name))
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    made = {}
    for bname, parent, head, tail in bones:
        b = arm.data.edit_bones.new(bname)
        b.head, b.tail = head, tail
        if parent:
            b.parent = made[parent]
        made[bname] = b
    bpy.ops.object.mode_set(mode="OBJECT")
    verts = [(-.3, -.1, 0), (.3, -.1, 0), (.3, -.1, 1.8), (-.3, -.1, 1.8)]
    body = bpy.data.objects.new(name + "Body", bpy.data.meshes.new(name + "Body"))
    body.data.from_pydata(verts, [], [(0, 1, 2, 3)])
    bpy.context.scene.collection.objects.link(body)
    body.parent = arm
    for bname, *_ in bones:
        body.vertex_groups.new(name=bname).add([0, 1, 2, 3], 0.25, "REPLACE")
    body.modifiers.new("Armature", "ARMATURE").object = arm
    return arm


def export(name, bones):
    clear()
    arm = make(name, bones)
    path = os.path.join(scratch, name + ".glb")
    for o in bpy.data.objects:
        o.select_set(True)
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB")
    return path


TRAV = [("ROOT", None, (0, 0, 0), (0, 0, .2)), ("spine_01", "ROOT", (0, 0, 1), (0, 0, 1.4)),
        ("l_leg_Hip", "ROOT", (-.1, 0, .95), (-.1, 0, .5)), ("r_leg_Hip", "ROOT", (.1, 0, .95), (.1, 0, .5))]
OTHER = [("Bone", None, (0, 0, 0), (0, 0, 1)), ("Bone2", "Bone", (0, 0, 1), (0, 0, 2))]

live.register()
trav = export("Zapper", TRAV)
other = export("Robot", OTHER)
clear()
live._ADOPT_SEEN.clear()

bpy.ops.import_scene.gltf(filepath=trav)   # the importer's defaults, as dragging the file in uses
bpy.ops.import_scene.gltf(filepath=other)
arms = {o.name: o for o in bpy.data.objects if o.type == "ARMATURE"}
t = next(o for o in arms.values() if "spine_01" in o.data.bones)
r = next(o for o in arms.values() if "Bone2" in o.data.bones)
ok("the importer drew spheres on the bones, as it does for a drag", any(pb.custom_shape for pb in t.pose.bones))
ok("there are Icosphere objects to tidy", any(o.name.startswith("Icosphere") for o in bpy.data.objects))

live.adopt_dragged()
ok("the dragged traveller is now a LiveLink traveller", bool(t.get("harmonious_traveller")))
ok("its name comes from the file", "Zapper" in str(t.get("harmonious_traveller")))
ok("no bone wears a sphere", not any(pb.custom_shape and not pb.custom_shape.name.startswith(live.STICK_SHAPE) for pb in t.pose.bones))
# the bones are drawn joint to joint (add-on 1.42.1: the importer's sticks ran sideways, a right leg's across to the left)
ok("the bones are drawn as sticks from joint to joint", live.has_straight_sticks(t))
for pb in t.pose.bones:   # as a traveller in a file saved with an earlier add-on
    pb.custom_shape = None
live._STRAIGHT_SEEN.clear()
live.straighten_old()
ok("a traveller set up by an earlier add-on gets them too", live.has_straight_sticks(t))
ok("bones are plain sticks", t.data.display_type == "STICK")
ok("Keep the body's proportions is on (joints turn, they don't stretch)", all(t.pose.bones["spine_01"].lock_location) and all(t.pose.bones["spine_01"].lock_scale))
ok("the travellers list has it", t in live.travellers())
ok("another armature is left as it was", not r.get("harmonious_traveller") and any(pb.custom_shape for pb in r.pose.bones))
ok("the sphere the other armature still uses stays", any(o.name.startswith("Icosphere") for o in bpy.data.objects))

# once the other armature is gone, the spheres go with the next tidy
bpy.data.objects.remove(r, do_unlink=True)
live.drop_bone_spheres()
ok("unused spheres and their collection are removed", not any(o.name.startswith("Icosphere") for o in bpy.data.objects) and not any(c.name.startswith("glTF_not_exported") for c in bpy.data.collections))

# a second pass changes nothing (each armature is looked at once)
before = len([c for pb in t.pose.bones for c in pb.constraints])
live.adopt_dragged()
ok("a second pass leaves it alone", len([c for pb in t.pose.bones for c in pb.constraints]) == before)

live.unregister()
print("ALL PASS" if not fails else "FAILED: %d" % len(fails))
sys.exit(1 if fails else 0)
