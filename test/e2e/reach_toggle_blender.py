# Move hands and feet switched off without the traveller moving (add-on 1.42.2, a player 2026-12-08: "when I use
# Move body part and then click the button to turn it off again, the body part jumps slightly to a new position").
# Two causes, both checked here on a stand-in with the traveller's joint names: the forearm/shin tip bone's IK still
# steered while the joints were put back, and the joint ranges came back and clamped joints the IK had left past them.
# On the real Korvax and Vy'keen travellers 50 random hand/foot/guide moves came back within 0.02 mm.
# Usage: <python with bpy> test/e2e/reach_toggle_blender.py
import os, sys, math, random
import bpy
from mathutils import Vector, Euler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "desktop", "addon"))
import harmonious_live_link as live

fails = []


def ok(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond:
        fails.append(name)


def build(arms=1.0, legs=1.0, leg_parent="ROOT"):
    """A stand-in laid out like the real traveller (seen in the owner's own model, 2026-11-25): Trajectory > ROOT, the
    spine and both hips hanging from ROOT, facing -Y with the "l_" side at -X. Arms and legs can be longer or shorter."""
    hip = 0.95 * legs + 0.0
    up0 = hip + 0.05
    J = {"Trajectory": (None, (0, 0, 0)), "ROOT": ("Trajectory", (0, 0, 0.02)), "spine_01": ("ROOT", (0, 0, up0)), "spine_02": ("spine_01", (0, 0, up0 + 0.15)), "spine_Top": ("spine_02", (0, 0, up0 + 0.32)),
         "neck_01_01": ("spine_Top", (0, 0, up0 + 0.5)), "neck_01_02": ("neck_01_01", (0, 0, up0 + 0.56)), "head_Top": ("neck_01_02", (0, 0, up0 + 0.8))}
    sh = up0 + 0.45
    for s, x in (("l", -1), ("r", 1)):
        J.update({s + "_arm_Clavicle": ("spine_Top", (0.04 * x, 0, sh)), s + "_arm_Shoulder": (s + "_arm_Clavicle", (0.2 * x, 0, sh)),
                  s + "_arm_Elbow": (s + "_arm_Shoulder", ((0.2 + 0.28 * arms) * x, 0, sh)), s + "_arm_Wrist": (s + "_arm_Elbow", ((0.2 + 0.54 * arms) * x, 0, sh)),
                  s + "_hand_03_01": (s + "_arm_Wrist", ((0.29 + 0.54 * arms) * x, 0, sh)),
                  s + "_leg_Hip": (leg_parent, (0.1 * x, 0, hip)), s + "_leg_Knee": (s + "_leg_Hip", (0.1 * x, -0.01, 0.09 + 0.43 * legs)),
                  s + "_leg_Ankle": (s + "_leg_Knee", (0.1 * x, 0, 0.09)), s + "_leg_Ball": (s + "_leg_Ankle", (0.1 * x, -0.13, 0.02)),
                  s + "_leg_Toe": (s + "_leg_Ball", (0.1 * x, -0.2, 0.02))})
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    data = bpy.data.armatures.new("Stand-in")
    arm = bpy.data.objects.new("Stand-in", data)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    kids = {}
    for n, (p, h) in J.items():
        kids.setdefault(p, []).append(n)
    for n, (p, h) in J.items():
        b = data.edit_bones.new(n)
        b.head = h
        first = kids.get(n, [None])[0]
        b.tail = J[first][1] if first and (Vector(J[first][1]) - Vector(h)).length > 1e-4 else (h[0], h[1] - 0.05, h[2])
    for n, (p, h) in J.items():
        if p:
            data.edit_bones[n].parent = data.edit_bones[p]
    bpy.ops.object.mode_set(mode="OBJECT")
    arm["harmonious_traveller"] = "Stand-in"
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return arm, J


arm, J = build()
live.apply_keep_shape(arm)
live.apply_natural(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="POSE")


def snap():
    bpy.context.view_layer.update()
    return {pb.name: (arm.matrix_world @ pb.matrix) for pb in arm.pose.bones}


def moved(a, b):
    d = t = 0.0
    for n in a:
        if n in b:
            d = max(d, (a[n].translation - b[n].translation).length)
            x = math.degrees(a[n].to_quaternion().rotation_difference(b[n].to_quaternion()).angle)
            t = max(t, min(x, 360 - x))
    return d, t


random.seed(3)
worst = (0.0, 0.0)
freed = False
for trial in range(12):
    live.set_reach(arm, True)
    for n in ("IK r hand", "IK l hand", "IK r foot", "IK l foot", "Bend r elbow", "Bend l knee"):
        pb = arm.pose.bones.get(n)
        if pb is None:
            continue
        pb.location = pb.location + Vector([random.uniform(-.3, .3) for _ in range(3)])
        if n.startswith("IK"):
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = Euler([random.uniform(-1.4, 1.4) for _ in range(3)])
    b = snap()
    live.set_reach(arm, False)
    a = snap()
    d, t = moved(a, b)
    worst = (max(worst[0], d), max(worst[1], t))
    freed = freed or any(live.FREE_JOINT in pb for pb in arm.pose.bones)
ok("switching Move hands and feet off leaves every joint where it was (%.5f m, %.3f deg)" % worst, worst[0] < 1e-4 and worst[1] < 0.05)
ok("the handle bones are gone", not any(pb.name.startswith(("IK ", "Bend ")) for pb in arm.pose.bones) and not live.reach_on(arm))
ok("a joint left past its range keeps it off for now", freed and all(pb.constraints[live.NATURAL].mute for pb in arm.pose.bones if live.FREE_JOINT in pb))
live.clear_pose(arm)
live.apply_natural(arm)
ok("Reset pose gives every joint its range back", not any(live.FREE_JOINT in pb for pb in arm.pose.bones)
   and not any(c.mute for pb in arm.pose.bones for c in pb.constraints if c.name == live.NATURAL))

print("ALL PASS" if not fails else "FAILED: " + "; ".join(fails), flush=True)
os._exit(1 if fails else 0)
