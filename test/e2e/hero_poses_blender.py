# The hero poses added 2026-11-25 (Ground strike, Hovering, Fists on hips, Ready crouch, Flying) on a stand-in
# skeleton with the traveller's joint names and a person's proportions; no game files needed. Checks where the body
# ends up, not how the real traveller's joint limits take it (that needs the game's model).
# Usage: <python with bpy> test/e2e/hero_poses_blender.py [folder for pictures of each pose]
import os, sys
import bpy
from mathutils import Vector

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "desktop", "addon"))
import harmonious_live_link as live

fails = []


def ok(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond:
        fails.append(name)


def build(arms=1.0, legs=1.0, leg_parent="ROOT", x_along=False):
    """A stand-in laid out like the real traveller (seen in the owner's own model, 2026-11-25): Trajectory > ROOT, the
    spine and both hips hanging from ROOT, facing -Y with the "l_" side at -X. Arms and legs can be longer or shorter.
    x_along: the legs' bones lie along their own X to the next joint, as the game's do (the joint ranges' twist is X)."""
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
    if x_along:
        for n in ("leg_Hip", "leg_Knee", "leg_Ankle"):
            for side in "lr":
                b = data.edit_bones[side + "_" + n]
                d = (b.children[0].head - b.head).normalized()
                y = d.cross(Vector((0, 0, 1)) if abs(d.z) < 0.9 else Vector((0, 1, 0))).normalized()
                b.tail = b.head + y * 0.05
                b.align_roll(d.cross(y))   # Z = X × Y, so X lies along the limb
    bpy.ops.object.mode_set(mode="OBJECT")
    arm["harmonious_traveller"] = "Stand-in"
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return arm, J


arm, J = build()

fwd, left, up = live.body_frame(arm)
ok("the stand-in faces -Y with its l_ side at -X, like the real traveller", fwd.y < -0.99 and left.x < -0.99)


def at(n):
    return arm.matrix_world @ arm.pose.bones[n].head


def along(a, b):
    v = (at(b) - at(a)).normalized()
    return Vector((v.dot(fwd), v.dot(left), v.dot(up)))   # forward, to its left, up


def pose(name):
    done = live.apply_ready_pose(arm, name)
    bpy.context.view_layer.update()
    return done


names = [p[0] for p in live.POSES]
new = ["Ground strike", "Hovering", "Fists on hips", "Ready crouch", "Flying"]
ok("the five poses are in the list, each with a description", all(n in names for n in new) and all(p[1] for p in live.POSES))
ok("the older poses are still there", all(n in names for n in ("Standing", "Hero", "Kneeling", "T-pose")))

# Ground strike is the owner's own pose, kept as bone turns for the real skeleton: here only that it goes on
ok("Ground strike (the owner's, as bone turns) applies", pose("Ground strike") and "bones" in live.POSES[names.index("Ground strike")][2]
   and len(live.POSE_BONES["Ground strike"]) > 30 and live.POSE_BONES["Ground strike"]["ROOT"]["location"][1] == 0)

# Hovering and Fists on hips are the owner's too (his Pose_8.blend): bone turns made for the real skeleton
for n, lift in (("Hovering", 0.6), ("Fists on hips", 0)):
    spec = live.POSES[names.index(n)]
    B = live.POSE_BONES.get(n, {})
    ok(n + " (the owner's, as bone turns) applies", pose(n) and "bones" in spec[2] and len(B) >= 30)
    ok("…only ROOT moves, and only up or down", [k for k, v in B.items() if "location" in v] == ["ROOT"] and B["ROOT"]["location"][1:] == (0, 0)
       and abs(B["ROOT"]["location"][0] - lift) < 0.02)
    ok("…it carries its own fingers on both hands", any(k.startswith("l_hand_") for k in B) and any(k.startswith("r_hand_") for k in B))
ok("Ready crouch applies", pose("Ready crouch"))
low = min(at(n).z for n in J if n not in ("ROOT", "Trajectory"))
ok("…nothing under the floor; the right knee and fist are down", low > -0.03 and at("r_leg_Knee").z < 0.2 and abs(at("r_arm_Wrist").z - 0.12) < 0.03)
ok("…the left knee is up in front, shin upright", (at("l_leg_Knee") - at("spine_01")).dot(fwd) > 0.3 and along("l_leg_Knee", "l_leg_Ankle").z < -0.9)
ok("…the head stays up and the hips' own bone near upright", along("neck_01_02", "head_Top").z > 0.95 and along("spine_01", "spine_02").z > 0.88)

ok("Flying applies", pose("Flying"))
body = along("spine_01", "spine_Top")
ok("…the whole body leans forward as one piece (about 65°)", 0.85 < body.x < 0.95 and 0.35 < body.z < 0.5)
ok("…the right arm reaches ahead, the legs trail behind", along("r_arm_Shoulder", "r_arm_Wrist").x > 0.85 and along("l_leg_Hip", "l_leg_Ankle").x < -0.8 and along("r_leg_Hip", "r_leg_Ankle").x < -0.7)
ok("…the left arm is back at the side, the head looks ahead", along("l_arm_Shoulder", "l_arm_Wrist").x < -0.4 and along("neck_01_02", "head_Top").z > 0.8)
ok("…well clear of the floor", min(at(n).z for n in J if n not in ("ROOT", "Trajectory")) > 0.5 and abs(at("spine_01").z - 1.3) < 0.02)

ok("Standing puts the body upright on the floor again", pose("Standing") and along("spine_01", "spine_Top").z > 0.99 and abs(at("l_leg_Ball").z - 0.02) < 0.02)

pics = len(sys.argv) > 1 and not sys.argv[1].startswith("-")
if pics:   # of the standard stand-in, before the others are built
    pass
if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):   # stick-figure pictures, side and front, for a look
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    try:
        from PIL import Image, ImageDraw
        for n in new:
            pose(n)
            im = Image.new("RGB", (900, 520), (14, 26, 34))
            d = ImageDraw.Draw(im)
            for col, (ax, flip) in enumerate(((fwd, 1), (left, 1))):
                ox = 230 + col * 450
                d.line([(ox - 200, 470), (ox + 200, 470)], fill=(60, 90, 100), width=2)
                for j, (p, h) in J.items():
                    if p and p not in ("ROOT", "Trajectory"):
                        a, b = at(p), at(j)
                        d.line([(ox + a.dot(ax) * 200, 470 - a.z * 200), (ox + b.dot(ax) * 200, 470 - b.z * 200)],
                               fill=(255, 120, 150) if j.startswith("r_") else (120, 200, 255) if j.startswith("l_") else (240, 240, 240), width=5)
                hd = at("head_Top")
                d.ellipse([ox + hd.dot(ax) * 200 - 16, 470 - hd.z * 200 - 6, ox + hd.dot(ax) * 200 + 16, 470 - hd.z * 200 + 26], outline=(240, 240, 240), width=3)
            d.text((20, 14), n + "   (left: from its right side, facing right; right: from behind; pink = right limbs)", fill=(220, 230, 235))
            im.save(os.path.join(out, n + ".png"))
    except ImportError:
        print("no PIL: pictures skipped")

# other bodies: the fist still finds the floor (or the lean stops at its limit), the feet stay down, the head up
for label, kw in (("short arms", {"arms": 0.8}), ("long arms", {"arms": 1.15}), ("long legs", {"legs": 1.15}), ("short legs", {"legs": 0.85}),
                  ("legs hung from the lowest spine bone", {"leg_parent": "spine_01"})):
    arm, J = build(**kw)
    for name in ("Ready crouch",):
        pose(name)
        k = arm.get("harmonious_plant", -1)
        fist = at("r_arm_Wrist").z
        feet = min(at("l_leg_Ball").z, at("r_leg_Ball").z, at("r_leg_Knee").z)
        print("   %s, %s: lean %.2f, fist %.2f m, lowest foot or knee %.2f m" % (label, name, k, fist, feet))
        ok("%s on a body with %s: fist down or the lean at its limit, feet down, head up, nothing under the floor" % (name, label),
           (abs(fist - 0.12) < 0.03 or k >= 0.99 or (k == 0 and fist <= 0.15)) and feet < 0.12 and along("neck_01_02", "head_Top").z > 0.9
           and min(at(n).z for n in J if n not in ("ROOT", "Trajectory")) > -0.04)

# 1.37.0 (owner 2026-12-06): wider hips (70 out, 30 in), toes (65 up), neck (60 back), clavicle (45 up); each range's
# larger end must swing the limb the intended way on both sides
import math
import mathutils
arm, J = build()
fwd, left, up = live.body_frame(arm)
lims, W = live.joint_limits(arm), arm.matrix_world


def widest(bone, want):
    """Degrees the joint allows towards `want`, on the axis that moves it that way most."""
    b = arm.data.bones[bone]
    R = W.to_3x3() @ b.matrix_local.to_3x3()
    kid = next(c for c in b.children if (c.head_local - b.head_local).length > 1e-4)
    line = (W @ kid.head_local) - (W @ b.head_local)
    best = (0, 0)
    for i in (1, 2):
        if lims[b.name][i] is None:
            continue
        for a in lims[b.name][i]:
            d = ((mathutils.Matrix.Rotation(a, 3, R.col[i].normalized()) @ line) - line).normalized().dot(want)
            if d > best[0]:
                best = (d, round(abs(math.degrees(a))))
    return best[1]


for s in "lr":
    out = (W @ arm.data.bones[s + "_leg_Hip"].head_local) - (W @ arm.data.bones[("r" if s == "l" else "l") + "_leg_Hip"].head_local)
    ok("%s hip opens 70 out and crosses 30 in" % s, widest(s + "_leg_Hip", out) == 70 and widest(s + "_leg_Hip", -out) == 30)
    ok("%s toes bend 65 up, 40 down" % s, widest(s + "_leg_Ball", up) == 65 and widest(s + "_leg_Ball", -up) == 40)
    ok("%s clavicle shrugs 45 up, 30 down" % s, widest(s + "_arm_Clavicle", up) == 45 and widest(s + "_arm_Clavicle", -up) == 30)
ok("the neck tips 60 back", any(r and round(math.degrees(r[0])) == -60 and round(math.degrees(r[1])) == 60
                                 for r in lims["neck_01_01"][1:3]))

# 1.42.3 (a player, 2026-12-08: "trying to make him sit cross legged … I don't think the hips bend like that"): a joint's
# turn is read twist first, then the side swing, then the bend, so a thigh lifted forward and opened out reads the same
# on both legs and the ranges don't throw it about
ok("the hip's turn is read twist, side, then bend (XZY)", lims["l_leg_Hip"][3] == "XZY" and lims["r_leg_Hip"][3] == "XZY")
ok("the thigh turns 100 on its own axis", [round(math.degrees(a)) for a in lims["l_leg_Hip"][0]] == [-100, 100])


def add_cape(arm):
    """Three chains of six joints from the upper back down to the floor behind the heels, like the game's cape."""
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    top = eb["spine_Top"].head.copy()
    for side, x in (("C", 0), ("L", -0.12), ("R", 0.12)):
        parent = eb["spine_Top"]
        for i in range(6):
            b = eb.new("cape_%s0_%d_jnt" % (side, i))
            b.head = (x * (1 + i * 0.5), 0.15 + 0.09 * i, top.z - 0.29 * i)
            b.tail = (b.head[0], b.head[1] + 0.09, b.head[2] - 0.29)
            b.parent = parent
            parent = b
    bpy.ops.object.mode_set(mode="POSE")
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"


arm, J = build(x_along=True)
ok("the x_along stand-in's thigh lies along its own X", (arm.data.bones["l_leg_Hip"].matrix_local.to_3x3().col[0].normalized()
   - (arm.data.bones["l_leg_Knee"].head_local - arm.data.bones["l_leg_Hip"].head_local).normalized()).length < 1e-3)
add_cape(arm)
fwd, left, up = live.body_frame(arm)
bpy.context.view_layer.objects.active = arm
live.pose_traveller(bpy.context, "ready:Sitting on the ground")
bpy.context.view_layer.update()
cape = [pb for pb in arm.pose.bones if pb.name.startswith("cape_")]
ok("a cape lies on the floor in Sitting on the ground (it went through it and held the traveller up)",
   min(at(pb.name).z for pb in cape) > -0.005 and at("l_leg_Hip").z < 0.35)
ok("…the cape lies behind the traveller", all((at(pb.name) - at("ROOT")).dot(fwd) < 0.05 for pb in cape))

ok("Sitting cross-legged is in the list", "Sitting cross-legged" in [p[0] for p in live.POSES])
live.pose_traveller(bpy.context, "ready:Sitting cross-legged")
bpy.context.view_layer.update()
hw = (at("l_leg_Hip") - at("r_leg_Hip")).length
ok("…with the joint ranges on, the knees stay out wide and the ankles tucked in front, between the hips",
   all(abs((at(s + "_leg_Knee") - at("ROOT")).dot(left)) > 2.5 * hw / 2 for s in "lr")
   and all(abs((at(s + "_leg_Ankle") - at("ROOT")).dot(left)) < hw for s in "lr")
   and all((at(s + "_leg_Ankle") - at("ROOT")).dot(fwd) > 0.15 for s in "lr"))
ok("…sitting on the floor, the cape too", at("l_leg_Hip").z < 0.3 and min(at(pb.name).z for pb in cape) > -0.005)

# a race neck beside the standard one (the Gek's face hangs on Gek_NeckJNT): it turns with the head in a pose
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
gn = eb.new("Gek_NeckJNT"); gn.head = eb["neck_01_01"].head + Vector((0, 0.02, 0)); gn.tail = gn.head + Vector((0, 0, 0.1)); gn.parent = eb["spine_Top"]
bpy.ops.object.mode_set(mode="OBJECT")
live.pose_traveller(bpy.context, "ready:Ground strike")
bpy.context.view_layer.update()
turn = lambda n: arm.pose.bones[n].matrix.to_quaternion() @ arm.pose.bones[n].bone.matrix_local.to_quaternion().inverted()
ok("a race neck (Gek_NeckJNT) turns with the head in a ready pose", turn("neck_01_02").angle > 0.05 and turn("neck_01_02").rotation_difference(turn("Gek_NeckJNT")).angle < 0.01)

print("ALL PASS" if not fails else "FAILED: " + "; ".join(fails))
sys.exit(1 if fails else 0)
