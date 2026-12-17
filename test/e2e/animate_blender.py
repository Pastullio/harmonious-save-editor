# Animate (add-on 1.44.0, owner 2026-12-15: type what happens, click, and it is acted out): reads sentences, then makes
# the animation with a stand-in traveller (the real skeleton's joint names and layout, skinned boxes) and a stand-in
# ship, and checks what the scene shows frame by frame. No game files.
# Usage: <python with bpy> test/e2e/animate_blender.py [folder: renders a picture sheet] [--video "words"]
import json, math, os, sys
import bpy
from mathutils import Vector, Matrix, Quaternion

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "desktop", "addon"))
import harmonious_live_link as live

fails = []


def ok(name, cond, why=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or why == "" else "   [%s]" % (why,)), flush=True)
    if not cond:
        fails.append(name)


# ---- reading
def read(t, **k):
    r = live.film_read(t, **k)
    return [(s["who"], s["do"], s.get("to") or s.get("pose", "").partition(":")[2] or None) for s in r["steps"]], r


got, r = read("have my character run up to his ship, get in and take off")
ok("the owner's sentence is read", got == [("him", "run", "ship"), ("him", "board", None), ("ship", "takeoff", None)] and not r["unread"], got)
ok("…without its comma too", read("have my character run up to his ship get in and take off")[0] == got)
got, r = read("The ship lands on a frozen planet, he gets out, walks to the camera and waves for 4 seconds")
ok("landing, getting out, the camera, a time and a place", got == [("ship", "land", None), ("him", "exit", None), ("him", "walk", "camera"), ("him", "wave", None)]
   and r["place"] == "FROZEN" and r["steps"][-1]["secs"] == 4, (got, r))
got, r = read("the ship flies past while he salutes")
ok("while: two at once", got == [("ship", "flyby", None), ("him", "pose", "Salute")] and r["steps"][1].get("with") == 1, got)
ok("he jumps in and flies away: the ship flies", read("he jumps in and flies away")[0] == [("him", "board", None), ("ship", "fly", None)])
got, r = read("Hovering to Ground strike in 1 second")
ok("pose to pose, with the time for the change", got == [("him", "pose", "Hovering"), ("him", "pose", "Ground strike")] and r["steps"][1]["change"] == 1, got)
ok("is running is a run, not the still pose", read("he is running to the ship")[0] == [("him", "run", "ship")])
ok("a saved pose by its name", read("he does my cool pose", saved=["My cool pose"])[0] == [("him", "pose", "My cool pose")])
ok("what isn't understood is said", read("he juggles bananas then waves")[1]["unread"] == ["he juggles bananas"])
ok("into space isn't a place", read("the ship flies off into space")[1]["place"] is None)
# 1.44.1 (owner 2026-12-15: "why does it break things into sections?"; his own words, with Bond and the gun)
got, r = read("Have Pastulio start walking, stop, turn towards camera, fire his gun as if he is james bond")
ok("the owner's James Bond sentence is read whole", got == [("him", "walk", None), ("him", "wait", None), ("him", "face", "camera"), ("him", "fire", None)] and not r["unread"]
   and all(s.get("style") == "cool" for s in r["steps"]) and r["steps"][0].get("rest"), (got, r))
got, r = read("he sneaks to the ship, aims his gun, fires three times at the ship and runs away")
ok("sneaking, aiming, three shots at the ship", got == [("him", "walk", "ship"), ("him", "aim", None), ("him", "fire", "ship"), ("him", "run", "away")] and r["steps"][0]["style"] == "sneaky" and r["steps"][2]["shots"] == 3, (got, r))
ok("shoots off, fires up the engines and points at the camera aren't shots", [x[1] for t_ in ("the ship shoots off into space", "he points at the camera") for x in read(t_)[0]] == ["fly", "pose"])
got, r = read("he walks confidently to the camera then slumps like a wet sock")
ok("a style by its adverb; one that isn't known is said", r["steps"][0]["style"] == "proud" and any("wet sock" in u for u in r["unread"]), r)
ok("like a hero still lands like a hero", read("he lands like a hero")[0] == [("him", "drop", None)])
for e in live.FILM_EXAMPLES:
    ok("example reads whole: " + e, read(e)[0] and not read(e)[1]["unread"])

# ---- a stand-in traveller and ship
live.register()
scene = bpy.context.scene


def mat(name, rgb):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*rgb, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.45
    return m


def traveller():
    """Trajectory > ROOT > spine and hips, facing -Y with l_ at -X, limbs' bones along their own X, as the game's."""
    import bmesh
    J = {"Trajectory": (None, (0, 0, 0)), "ROOT": ("Trajectory", (0, 0, 0.02)), "spine_01": ("ROOT", (0, 0, 1.0)), "spine_02": ("spine_01", (0, 0, 1.15)), "spine_Top": ("spine_02", (0, 0, 1.32)),
         "neck_01_01": ("spine_Top", (0, 0, 1.5)), "neck_01_02": ("neck_01_01", (0, 0, 1.56)), "head_Top": ("neck_01_02", (0, 0, 1.8))}
    for s, x in (("l", -1), ("r", 1)):
        J.update({s + "_arm_Clavicle": ("spine_Top", (0.04 * x, 0, 1.45)), s + "_arm_Shoulder": (s + "_arm_Clavicle", (0.2 * x, 0, 1.45)), s + "_arm_Elbow": (s + "_arm_Shoulder", (0.48 * x, 0, 1.45)),
                  s + "_arm_Wrist": (s + "_arm_Elbow", (0.74 * x, 0, 1.45)), s + "_hand_03_01": (s + "_arm_Wrist", (0.83 * x, 0, 1.45)),
                  **({"r_hand_socket_Aux": ("r_arm_Wrist", (0.80, -0.01, 1.44))} if s == "r" else {}),
                  s + "_leg_Hip": ("ROOT", (0.1 * x, 0, 0.95)), s + "_leg_Knee": (s + "_leg_Hip", (0.1 * x, -0.01, 0.52)), s + "_leg_Ankle": (s + "_leg_Knee", (0.1 * x, 0, 0.09)),
                  s + "_leg_Ball": (s + "_leg_Ankle", (0.1 * x, -0.13, 0.02)), s + "_leg_Toe": (s + "_leg_Ball", (0.1 * x, -0.2, 0.02))})
    data = bpy.data.armatures.new("Stand-in")
    arm = bpy.data.objects.new("Stand-in", data)
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    kids = {}
    for n, (p, _h) in J.items():
        kids.setdefault(p, []).append(n)
    for n, (p, h) in J.items():
        b = data.edit_bones.new(n)
        b.head = h
        k = kids.get(n, [None])[0]
        d = (Vector(J[k][1]) - Vector(h)) if k else Vector((0, -0.05, 0))
        d = d.normalized() if d.length > 1e-4 else Vector((0, -1, 0))
        y = d.cross(Vector((0, 0, 1)) if abs(d.z) < 0.9 else Vector((0, 1, 0))).normalized()
        b.tail = b.head + y * 0.05
        b.align_roll(d.cross(y))
        if n == "r_hand_socket_Aux":      # the game's: the arm along its -X, the fingers curl to +Y, the thumb at +Z
            b.tail = b.head + Vector((0, 0, -0.05))
            b.align_roll(Vector((0, -1, 0)))
    for n, (p, _h) in J.items():
        if p:
            data.edit_bones[n].parent = data.edit_bones[p]
    bpy.ops.object.mode_set(mode="OBJECT")
    # a body of boxes, one per bone
    suit, trim, visor = mat("suit", (0.75, 0.78, 0.82)), mat("trim", (0.05, 0.42, 0.55)), mat("visor", (0.02, 0.03, 0.05))
    bm, groups = bmesh.new(), []
    W = {"spine_01": 0.15, "spine_02": 0.17, "spine_Top": 0.19, "neck_01_01": 0.07, "neck_01_02": 0.14, "arm_Clavicle": 0.07, "arm_Shoulder": 0.065, "arm_Elbow": 0.055, "arm_Wrist": 0.045,
         "leg_Hip": 0.09, "leg_Knee": 0.07, "leg_Ankle": 0.055, "leg_Ball": 0.05}
    for n, (p, h) in J.items():
        w, k = W.get(n) or W.get(n[2:]), kids.get(n, [None])[0]
        if not w or not k:
            continue
        a, b = Vector(h), Vector(J[k][1])
        new = bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=1)["verts"]
        d = b - a
        M = Matrix.Translation((a + b) / 2) @ d.to_track_quat("Z", "Y").to_matrix().to_4x4() @ Matrix.Diagonal((w, w * 0.8 if "spine" in n else w, d.length / 2 + w * 0.5, 1))
        for v in new:
            v.co = M @ v.co
            for f in v.link_faces:
                f.material_index = 1 if n[2:] in ("arm_Elbow", "leg_Knee", "leg_Ankle", "leg_Ball", "arm_Wrist") else 2 if n == "neck_01_02" else 0
        groups.append((n, new))
    bm.verts.index_update()
    groups = [(n, [v.index for v in new]) for n, new in groups]
    me = bpy.data.meshes.new("Stand-in Body")
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    for m in (suit, trim, visor):
        me.materials.append(m)
    o = bpy.data.objects.new("Stand-in Body", me)
    scene.collection.objects.link(o)
    for n, which in groups:
        o.vertex_groups.new(name=n).add(which, 1.0, "REPLACE")
    o.parent = arm
    o.modifiers.new("Armature", "ARMATURE").object = arm
    arm["harmonious_traveller"] = "Stand-in"
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    live.apply_natural(arm)
    bpy.context.view_layer.update()
    return arm


def ship(name="Test Fighter", nose=-1, scale=1.0):
    """Parts named as DryDock names a starship's, the nose to nose*Y, hung on "(move me)" like a real one."""
    white, dark, glass, hot = mat("paint", (0.72, 0.2, 0.06)), mat("metal", (0.12, 0.13, 0.15)), mat("glass", (0.02, 0.08, 0.12)), mat("hot", (0.1, 0.6, 0.8))
    coll = bpy.data.collections.new(name)
    coll[live.BACKDROP] = "starship:" + name
    scene.collection.children.link(coll)

    def part(n, kind, at, size, m):
        if kind == "cone":
            bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=1, radius2=0.25, depth=2, rotation=(math.radians(90) * (1 if nose < 0 else -1), 0, 0))
        elif kind == "ball":
            bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=1)
        elif kind == "tube":
            bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=1, depth=2, rotation=(math.radians(90), 0, 0))
        else:
            bpy.ops.mesh.primitive_cube_add(size=2)
        o = bpy.context.active_object
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
        o.name, o.scale = n, [v * scale for v in size]
        o.location = (at[0] * scale, at[1] * nose * scale, at[2] * scale)
        o.data.materials.append(m)
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    part("Hull", "tube", (0, -1.2, 1.7), (1.0, 3.2, 0.75), white)
    part("Cockpit C", "cone", (0, 3.4, 1.65), (0.95, 1.6, 0.7), white)
    part("Cockpit C Glass", "ball", (0, 2.5, 2.15), (0.62, 1.2, 0.5), glass)
    for s, x in (("L", -1), ("R", 1)):
        part("Wings S13 %s Wing" % s, "box", (2.6 * x, -2.2, 1.7), (1.9, 1.1, 0.08), white)
        part("Engines A %s" % s, "tube", (1.35 * x, -3.6, 1.8), (0.55, 1.5, 0.55), dark)
        part("Thrusters %s" % s, "tube", (1.35 * x, -5.15, 1.8), (0.42, 0.1, 0.42), hot)
        part("Landing Gear %s" % s, "box", (1.1 * x, -2.2, 0.55), (0.12, 0.3, 0.55), dark)
    part("Landing Gear Front", "box", (0, 2.2, 0.55), (0.1, 0.25, 0.55), dark)
    live._make_parts_backdrop(bpy.context, coll, name)
    return coll


for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
arm = traveller()
coll = ship()
handle = live.backdrop_empty(coll)
body = live.traveller_meshes(arm)[0]
scene.render.fps = 24
bpy.context.view_layer.update()
home_arm, home_ship = arm.matrix_world.copy(), handle.matrix_world.copy()
gear = [o for o in coll.all_objects if "Gear" in o.name]
gear_at = {o.name: o.matrix_world.copy() for o in gear}
cams = len(bpy.data.cameras)


def make(text, **opts):
    scene.harmonious_film_text = text
    for k, v in {"place": "NONE", "camera": "FILM", "flip": False, **opts}.items():
        setattr(scene, "harmonious_film_" + k, v)
    res = bpy.ops.harmonious.film_make()
    return live.film_info(scene) if res == {"FINISHED"} else None


def walk_through(info, points=("l_leg_Ball", "r_leg_Ball")):
    out = []
    for f in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(f)
        out.append({"f": f, "pos": arm.matrix_world.translation.copy(), "fwd": live.body_frame(arm)[0], "shown": not body.hide_render, "ship": handle.matrix_world.copy(),
                    "cam": scene.camera.matrix_world.copy(), "gear": [not o.hide_render for o in gear], **{n: arm.matrix_world @ arm.pose.bones[n].head for n in points + ("ROOT", "spine_01", "head_Top")}})
    return out


if "--video" not in sys.argv:
    # ---- the owner's sentence
    S = live.FilmShip(bpy.context, coll, 24)
    info = make("have my character run up to his ship, get in and take off")
    ok("the owner's sentence makes an animation", info and [s["say"] for s in info["steps"]] == ["Traveller: runs to the ship", "Traveller: gets in the ship", "Ship: takes off"], info)
    F = walk_through(info)
    run, board, off = info["steps"]
    at = lambda s: F[s["a"] - 1:s["b"]]
    moved = [(q["pos"] - p["pos"]).xy.length for p, q in zip(at(run), at(run)[1:])]
    ok("he runs at least 10 m, at a run's speed", sum(moved) > 10 and 3.0 < max(moved) * 24 < 5.5, (sum(moved), max(moved) * 24))
    ok("…speeding up and slowing down, with no jumps", max(abs(b - a) for a, b in zip(moved, moved[1:])) * 24 * 24 < 20, max(abs(b - a) for a, b in zip(moved, moved[1:])) * 576)
    turns = [p["fwd"].dot((q["pos"] - p["pos"]).normalized()) for p, q in zip(at(run), at(run)[1:]) if (q["pos"] - p["pos"]).length > 0.1]
    ok("…facing the way he goes", min(turns) > 0.8, min(turns))
    low = [min(p["l_leg_Ball"].z, p["r_leg_Ball"].z) for p in at(run)]
    ok("…feet never under the ground, and one comes down to it every step", min(low) > -0.03 and all(min(low[i:i + 9]) < 0.06 for i in range(0, len(low) - 9)), (min(low), max(min(low[i:i + 9]) for i in range(0, len(low) - 9))))
    slid = []
    for p, q in zip(at(run)[8:-14], at(run)[9:-13]):
        for n in ("l_leg_Ball", "r_leg_Ball"):
            if p[n].z < 0.032 and q[n].z < 0.032:
                slid.append((q[n] - p[n]).xy.length)
    ok("…a foot on the ground stays put (under 4 cm a frame while the body goes 18)", slid and sorted(slid)[len(slid) // 2] < 0.04, (len(slid), sorted(slid)[len(slid) // 2] if slid else None, max(slid or [0])))
    q = F[run["b"] - 1]
    ok("he ends beside the cockpit, facing it, clear of the hull", (q["pos"] - home_ship.translation).length < 12 and abs((q["pos"] - S.centre).dot(S.side)) > S.seat_half + 0.3 and q["fwd"].dot((S.seat - q["pos"]).normalized()) > 0.5)
    ok("he gets in: shown until the jump ends, hidden after it and while the ship flies", F[board["a"] - 1]["shown"] and not F[board["b"] - 1]["shown"] and not any(p["shown"] for p in at(off)))
    ok("…in the view too", body.hide_viewport)
    ok("the ship stands still until then", all((p["ship"].translation - home_ship.translation).length < 1e-4 for p in F[:off["a"] - 1]))
    z = [p["ship"].translation.z for p in at(off)]
    far = at(off)[-1]["ship"].translation - home_ship.translation
    ok("the ship goes up and away, nose first", min(z) > home_ship.translation.z - 0.1 and far.z > 15 and far.xy.length > 60 and far.normalized().dot(S.nose) > 0.8, far)
    ok("the nose is found from its parts (cockpit at -Y)", S.sure and S.nose.y < -0.99)
    ok("the landing gear folds away and goes", all(F[0]["gear"]) and not any(F[-1]["gear"]))
    ok("the camera is never inside the ship at rest, nor under the ground", all(not (abs((p["cam"].translation - S.centre).dot(S.nose)) < S.long / 2 and abs((p["cam"].translation - S.centre).dot(S.side)) < S.wide / 2 and p["cam"].translation.z < S.hi.z) and p["cam"].translation.z > 0.3 for p in F[:off["a"] + 20]))

    def seen(p, what):
        cam = scene.camera
        v = p["cam"].inverted() @ what
        half = math.atan(18.0 / cam.data.lens)
        return v.z < 0 and abs(v.x / -v.z) < math.tan(half) and abs(v.y / -v.z) < math.tan(half) * 9 / 16 * 1.02

    def in_view(F):
        n = 0
        for p in F:
            scene.frame_set(p["f"])
            mid = p["ship"] @ home_ship.inverted() @ S.centre
            if (p["shown"] and seen(p, p["spine_01"])) or seen(p, mid):
                n += 1
        return n / len(F)
    ok("someone is in the picture all the time", in_view(F) > 0.97, in_view(F))

    # ---- putting back
    ok("Clear runs", bpy.ops.harmonious.film_clear() == {"FINISHED"})
    same = lambda a, b: all(abs(a[i][j] - b[i][j]) < 1e-4 for i in range(4) for j in range(4))
    ok("…traveller, ship and gear are back where they were", same(arm.matrix_world, home_arm) and same(handle.matrix_world, home_ship) and all(same(o.matrix_world, gear_at[o.name]) for o in gear))
    ok("…he shows, nothing is animated and nothing is left over", not body.hide_render and not body.hide_viewport and not any(a.get(live.FILM_TAG) for a in bpy.data.actions) and len(bpy.data.cameras) == cams
       and not any(o.get(live.FILM_TAG) for o in bpy.data.objects) and (scene.frame_start, scene.frame_end) == (1, 250) and live.FILM not in scene)

    # ---- loose, not stiff (owner 2026-12-15: "not so stiff", "his arms shouldn't be squeezed at this side")
    def bodies(info):
        out, up, low_ = [], Vector((0, 0, 1)), ["l_leg_Ball", "r_leg_Ball"]
        for f in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(f)
            h = {n: arm.matrix_world @ arm.pose.bones[n].head for n in ("l_leg_Hip", "r_leg_Hip", "l_arm_Shoulder", "r_arm_Shoulder", "l_arm_Elbow", "r_arm_Elbow", "l_arm_Wrist", "r_arm_Wrist", "ROOT", "head_Top", "l_leg_Ball", "r_leg_Ball")}
            fwd = -(arm.matrix_world.to_3x3() @ Vector((0, 1, 0))).normalized()
            side = fwd.cross(up)
            turned = lambda a, b: math.atan2((h[a] - h[b]).dot(fwd), abs((h[a] - h[b]).dot(side)))
            neck = arm.pose.bones["neck_01_02"]
            face = (arm.matrix_world.to_3x3() @ (neck.matrix.to_3x3() @ neck.bone.matrix_local.to_3x3().inverted()) @ Vector((0, -1, 0)))
            out.append({"hips": turned("l_leg_Hip", "r_leg_Hip"), "chest": turned("l_arm_Shoulder", "r_arm_Shoulder"), "fwd": fwd, "face": face, "h": h,
                        "clear": {s: abs((h[s + "_arm_Elbow"] - h["ROOT"]).dot(side)) - abs((h[s + "_arm_Shoulder"] - h["ROOT"]).dot(side)) for s in "lr"},
                        "reach": {s: (h[s + "_arm_Wrist"] - h[s + "_arm_Shoulder"]).dot(fwd) for s in "lr"}})
        return out
    info = make("he walks 6 meters")
    B = bodies(info)[30:80]
    span = lambda v: max(v) - min(v)
    ok("walking: the hips turn", span([b["hips"] for b in B]) > 0.15, span([b["hips"] for b in B]))
    ok("…and the shoulders turn against them", span([b["chest"] for b in B]) > 0.15 and sum(b["hips"] * b["chest"] for b in B) < 0, span([b["chest"] for b in B]))
    aside = lambda B: min(sum(abs((b["h"][s + "_arm_Wrist"] - b["h"]["ROOT"]).dot(b["fwd"].cross(Vector((0, 0, 1))))) for b in B) / len(B) for s in "lr")
    ok("…the hands hang well clear of the body (they were 6 cm out from the shoulder)", aside(B) > 0.30, aside(B))
    ok("…the hands pass the body both ways", all(min(b["reach"][s] for b in B) < -0.02 and max(b["reach"][s] for b in B) > 0.2 for s in "lr"), [(min(b["reach"][s] for b in B), max(b["reach"][s] for b in B)) for s in "lr"])
    info = make("he waits 6 seconds")
    B = bodies(info)
    ok("standing: the arms hang clear, no two sides alike", aside(B) > 0.33 and abs(B[0]["reach"]["l"] - B[0]["reach"]["r"]) > 0.02, B[0]["clear"])
    ok("…he shifts his weight and is never quite still", span([b["h"]["ROOT"].x for b in B]) > 0.03 and all((q["h"]["head_Top"] - p["h"]["head_Top"]).length > 1e-5 for p, q in zip(B, B[1:])), span([b["h"]["ROOT"].x for b in B]))
    ok("…on feet that stay where they are", max((b["h"][n] - B[0]["h"][n]).length for b in B for n in ("l_leg_Ball", "r_leg_Ball")) < 0.02, max((b["h"][n] - B[0]["h"][n]).length for b in B for n in ("l_leg_Ball", "r_leg_Ball")))
    info = make("he walks 3 meters, turns around, waves then runs away in a hurry")
    B = bodies(info)
    _w, turn, wave, gone = info["steps"]
    T = B[turn["a"] - 1:turn["b"]]
    ahead = [abs(b["fwd"].xy.angle_signed(b["face"].xy, 0.0)) for b in T]
    ok("turning: the head gets there before the body", max(ahead) > 0.3, max(ahead))
    k = next(i for i in range(gone["a"] - 1, len(B)) if B[i]["fwd"].angle(B[wave["b"] - 2]["fwd"]) > 0.7 or (B[i]["h"]["ROOT"] - B[gone["a"] - 1]["h"]["ROOT"]).length > 0.5)
    ok("the waving arm is down before he runs off", B[k]["h"]["r_arm_Wrist"].z < B[k]["h"]["r_arm_Shoulder"].z - 0.1, (B[k]["h"]["r_arm_Wrist"].z, B[k]["h"]["r_arm_Shoulder"].z))
    far_ = [max((q["h"][n] - q["h"]["ROOT"] - p["h"][n] + p["h"]["ROOT"]).length for n in ("l_arm_Wrist", "r_arm_Wrist", "head_Top")) for p, q in zip(B, B[1:])]
    ok("…and nothing pops", max(far_) < 0.22, (max(far_), far_.index(max(far_))))

    # ---- the other way round, in a place
    info = make("The ship lands on a desert planet, he gets out, walks to the camera and waves", place="NONE")
    F = walk_through(info)
    land, out, walk, wave = info["steps"]
    ok("a landing: from far off to its place, hidden traveller", (F[0]["ship"].translation - home_ship.translation).length > 60 and same(F[land["b"] - 1]["ship"], home_ship) and not any(p["shown"] for p in F[:out["a"] - 1]))
    ok("…the gear comes out before it touches the ground", not any(F[0]["gear"]) and all(F[land["b"] - 1]["gear"]))
    ok("he gets out onto the ground and walks at a walk's speed", F[out["b"] - 1]["shown"] and abs(F[out["b"] - 1]["pos"].z) < 0.01
       and 0.8 < max((b["pos"] - a["pos"]).length for a, b in zip(F[walk["a"] - 1:walk["b"]], F[walk["a"]:walk["b"]])) * 24 < 1.8)
    low = [min(p["l_leg_Ball"].z, p["r_leg_Ball"].z) for p in F[walk["a"] - 1:walk["b"]]]
    ok("…a foot always on the ground, none under it", -0.03 < min(low) and max(low) < 0.06, (min(low), max(low)))
    scene.frame_set(wave["a"] + 24)
    ok("he waves with his right hand up", (arm.matrix_world @ arm.pose.bones["r_arm_Wrist"].head).z > 1.5)
    ok("the place's words make a ground and a sky", scene.world.get(live.FILM_TAG) == 1 and bpy.data.objects.get("Film ground") is not None and info["place"] == "DESERT")
    ok("…which never count as this file's build", not any(o.get(live.FILM_TAG) for o in live.scene_build_objects(scene)))

    # ---- made again over itself, two at once, pose to pose, a hero's landing
    info = make("the ship takes off while he waves")
    a, b = info["steps"]
    ok("made again: the last one is gone; two at once start together", a["a"] == b["a"] and bpy.data.objects.get("Film ground") is None and len([x for x in bpy.data.actions if x.get(live.FILM_TAG) and x.name.startswith("Harmonious film: Stand-in")]) == 1, (a, b))
    info = make("Hovering to Ground strike in 1 second")
    F = walk_through(info)
    k = info["steps"][1]
    ok("pose to pose: a second from Hovering's height to the floor", F[0]["ROOT"].z > 0.4 and F[k["a"] + 23]["ROOT"].z < F[0]["ROOT"].z - 0.4)
    steps_ = [(q["head_Top"] - p["head_Top"]).length for p, q in zip(F, F[1:])]
    ok("…smoothly", max(steps_) < 0.16, max(steps_))
    info = make("he drops from the sky in a superhero landing, then stands with fists on hips")
    F = walk_through(info)
    ok("a superhero landing: from high up to the ground", [s["say"] for s in info["steps"]] == ["Traveller: superhero landing", "Traveller: Fists on hips"] and F[0]["pos"].z > 8 and abs(F[-1]["pos"].z) < 0.01, info["steps"])
    info = make("the ship circles, then lands. he runs away")
    F = walk_through(info)
    ok("a circle ends where it began and the ship comes down", same(F[-1]["ship"], home_ship), F[-1]["ship"])
    for cam in ("WIDE", "KEEP"):
        ok("the camera setting %s works" % cam, make("he walks to the ship", camera=cam) is not None)

    # ---- the camera's manners
    info = make("The ship flies past while he waves", place="DESERT")
    F = walk_through(info)
    ok("a fly-past keeps him in the picture", all(seen(p, p["spine_01"]) for p in F), sum(seen(p, p["spine_01"]) for p in F) / len(F))
    info = make("he walks to the ship, turns to the camera and salutes", camera="WIDE")
    F = walk_through(info)
    to = (F[-1]["cam"].translation - F[-1]["pos"])
    to.z = 0
    ok("one wide shot: on his side of the ship, and he turns to that camera", (F[-1]["cam"].translation - S.centre).dot(S.side) * (F[-1]["pos"] - S.centre).dot(S.side) > 0 and F[-1]["fwd"].dot(to.normalized()) > 0.95, F[-1]["fwd"].dot(to.normalized()))

    # ---- the video button: an MP4 in the folder, the picture settings put back (one ray a pixel: any engine will do)
    import tempfile
    make("he salutes")
    scene.frame_end = 3
    before = (scene.render.filepath, scene.render.resolution_x, scene.render.resolution_y, scene.render.image_settings.file_format, scene.render.film_transparent)
    real, folder = live.set_quality, tempfile.mkdtemp()

    def quick(sc, best):
        sc.render.engine = "CYCLES"
        sc.cycles.samples, sc.cycles.max_bounces, sc.cycles.use_denoising = 1, 0, False
    live.set_quality = quick
    live.LINK["exports"] = folder
    bpy.ops.harmonious.film_render()
    live.set_quality = real
    live.LINK["exports"] = ""
    made = os.listdir(folder)
    ok("Render the video writes one MP4 with a plain name", len(made) == 1 and made[0].startswith("Animation ") and made[0].endswith(".mp4") and "-0003" not in made[0] and os.path.getsize(os.path.join(folder, made[0])) > 1000, made)
    ok("…and puts the picture settings back", before == (scene.render.filepath, scene.render.resolution_x, scene.render.resolution_y, scene.render.image_settings.file_format, scene.render.film_transparent))

    # ---- the owner's James Bond: one shot, no stops between, a level barrel at the camera, a flash and a kick
    import bmesh
    bpy.ops.harmonious.film_clear()

    def gun():
        """A pistol in the socket's own axes, as hold_tool leaves one: barrel along the arm, grip down from the hand."""
        me, bm = bpy.data.meshes.new("Test pistol"), bmesh.new()
        for at_, size in (((0.12, -0.06, 0), (0.30, 0.05, 0.035)), ((0.0, 0.01, 0), (0.05, 0.13, 0.03))):
            for v in bmesh.ops.create_cube(bm, size=1)["verts"]:
                v.co = Vector(at_) + Vector([a * b for a, b in zip(v.co, size)])
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat("gun", (0.05, 0.05, 0.06)))
        o = bpy.data.objects.new("Test pistol", me)
        scene.collection.objects.link(o)
        o.parent, o.parent_type, o.parent_bone = arm, "BONE", "r_hand_socket_Aux"
        o["harmonious_tool"] = "Test pistol"
        pb = arm.pose.bones["r_hand_socket_Aux"]
        # the arm at rest goes out along +X with the thumb forward (-Y): the barrel +X on the thumb's side, the grip out of the fist
        bpy.context.view_layer.update()
        o.matrix_world = arm.matrix_world @ pb.matrix @ pb.bone.matrix_local.inverted() @ Matrix.Translation(pb.bone.head_local)
        return o
    pistol = gun()
    info = make("Have Pastulio start walking from the left, stop, turn towards camera, fire his gun twice as if he is james bond", place="DESERT")
    F = walk_through(info, ("l_leg_Ball", "r_leg_Ball", "r_arm_Wrist", "r_arm_Shoulder"))
    ok("all of it understood", not info["notes"] and [s["say"] for s in info["steps"]] == ["Traveller: walks ahead", "Traveller: waits (cool)", "Traveller: turns to the camera (cool)", "Traveller: fires 2 times (cool)"] or
       [s["say"].replace(" (cool)", "") for s in info["steps"]] == ["Traveller: walks ahead", "Traveller: waits", "Traveller: turns to the camera", "Traveller: fires 2 times"], (info["notes"], info["steps"]))
    ok("one shot, not a cut per move", info["cuts"] == [1], info["cuts"])
    jumps = [(q["cam"].translation - p["cam"].translation).length for p, q in zip(F, F[1:])]
    ok("…the camera never jumps", max(jumps) < 0.2, max(jumps))
    w, stop, turn, fire = info["steps"]
    go = F[w["a"] + 30]
    right = go["cam"].to_3x3().col[0]
    ok("from the left: he crosses the picture to the right", (F[w["a"] + 31]["pos"] - go["pos"]).normalized().dot(right) > 0.8)
    G = F[fire["a"] + 3]         # aimed, before the first shot
    to = G["cam"].translation - G["pos"]
    to.z = 0
    ok("he faces the camera when he fires", G["fwd"].dot(to.normalized()) > 0.97, G["fwd"].dot(to.normalized()))
    scene.frame_set(G["f"])
    T = live.FilmTraveller.__new__(live.FilmTraveller)
    T.arm, T.size = arm, 1.0
    tip, way = T.barrel()
    ok("…his arm out, the barrel level and at the camera", way.dot(G["fwd"]) > 0.95 and abs(way.z) < 0.12 and (G["r_arm_Wrist"] - G["r_arm_Shoulder"]).normalized().dot(G["fwd"]) > 0.93, (way, way.dot(G["fwd"])))
    ok("…and held upright", (arm.matrix_world @ arm.pose.bones["r_hand_socket_Aux"].matrix).to_3x3().col[2].normalized().z > 0.9, (arm.matrix_world @ arm.pose.bones["r_hand_socket_Aux"].matrix).to_3x3().col[2].normalized())
    flash = bpy.data.objects["Film flash"]
    lit, off = [], []
    for p in F:
        scene.frame_set(p["f"])
        if not flash.hide_render:
            lit.append(p["f"])
            off.append((flash.matrix_world.translation - T.barrel()[0]).length)
    ok("two flashes, at the muzzle", len([f for f in lit if f - 1 not in lit]) == 2 and off[0] < 0.25 and fire["a"] < lit[0] and lit[-1] < fire["b"], (lit, off))
    hand = [p["r_arm_Wrist"].z for p in F]
    ok("…and the arm kicks up after each", max(hand[lit[0]:lit[0] + 4]) > hand[lit[0] - 2] + 0.08, (hand[lit[0] - 2], max(hand[lit[0]:lit[0] + 4])))
    still, longest = 0, 0
    for p, q in zip(F[w["a"]:turn["b"]], F[w["a"] + 1:turn["b"]]):
        still = still + 1 if max((q[n] - p[n]).length for n in ("head_Top", "r_arm_Wrist", "l_leg_Ball", "r_leg_Ball")) < 0.004 else 0
        longest = max(longest, still)
    ok("no standing about between moves (the stop itself is a third of a second)", longest < 14, longest)
    info = make("he walks ahead, waves, then salutes", place="NONE")
    ok("walk, wave, salute: one shot too", info["cuts"] == [1], info["cuts"])
    speeds = {}
    for st_ in ("as if he is tired", "confidently", "like a thief", ""):
        info = make("he walks 6 meters " + st_)
        F = walk_through(info)
        W = F[info["steps"][0]["a"] - 1:info["steps"][0]["b"]]
        low = [min(p["l_leg_Ball"].z, p["r_leg_Ball"].z) for p in W]
        mid_ = W[len(W) // 2]
        speeds[st_] = (max((b["pos"] - a["pos"]).length for a, b in zip(W, W[1:])) * 24, sum(p["head_Top"].z for p in W[20:-20]) / len(W[20:-20]))
        ok("walking %s: feet on the ground, none under it" % (st_ or "as anyone"), -0.03 < min(low) and max(low) < 0.075, (min(low), max(low)))
    ok("tired is slower, confident faster, a thief lower", speeds["as if he is tired"][0] < speeds[""][0] < speeds["confidently"][0] and speeds["like a thief"][1] < speeds[""][1] - 0.1, speeds)
    bpy.data.objects.remove(pistol, do_unlink=True)
    info = make("he fires his gun")
    ok("without a multi-tool he still does it, and it's said", any("no multi-tool" in n for n in info["notes"]))
    bpy.ops.harmonious.film_clear()
    ok("Clear takes the flash, the bolt and their light away", not any(o.name.startswith("Film") for o in bpy.data.objects) and not any(l.name.startswith("Film") for l in bpy.data.lights))

    # ---- what can't be done is said
    info = make("he gets in, then he waves")
    ok("waving inside the ship is left out and said", len(info["steps"]) == 1 and any("inside the ship" in n for n in info["notes"]), info["notes"])
    try:
        bad = make("bananas")
    except RuntimeError:
        bad = None
    ok("nothing to act out: refused", bad is None)
    bpy.ops.harmonious.film_clear()

    # ---- other ships: nose the other way, then a tall one (lifted aboard)
    for c in [coll]:
        for o in list(c.all_objects):
            bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.collections.remove(c)
    coll = ship("Backwards", nose=1)
    S = live.FilmShip(bpy.context, coll, 24)
    ok("a ship built facing +Y is found too, and can be turned round by hand", S.nose.y > 0.99 and live.FilmShip(bpy.context, coll, 24, True).nose.y < -0.99)
    for o in list(coll.all_objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.collections.remove(coll)
    coll = ship("Big Corvette", scale=4)
    handle = live.backdrop_empty(coll)
    info = make("he runs to the ship, gets in and it takes off")
    ok("a tall ship: he is lifted aboard", info is not None and len(info["steps"]) == 3, info)
    gear = [o for o in coll.all_objects if "Gear" in o.name]
    F = walk_through(info)
    b = info["steps"][1]
    ok("…standing clear of the hull first, then up to the cockpit", max(p["pos"].z for p in F[b["a"] - 1:b["b"]]) > 4)

    bpy.ops.harmonious.film_clear()

    # a corvette from a .blend: one empty draws all its parts, which carry the game's part IDs
    for o in list(coll.all_objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.collections.remove(coll)
    coll = bpy.data.collections.new("My Corvette")
    coll[live.BACKDROP] = "C:/corvette.blend"
    scene.collection.children.link(coll)
    for n, (at, size) in enumerate((((0, 0, 3), (4, 12, 2)), ((0, 7, 4), (2, 3, 2)), ((2, -7, 3), (1, 2, 1)), ((-2, -7, 3), (1, 2, 1)))):
        bpy.ops.mesh.primitive_cube_add(size=1, location=at)
        o = bpy.context.active_object
        o.scale, o.name, o["ObjectID"] = size, "part %d" % n, "^" + ("B_STR_A", "B_COK_D", "B_TRU_F", "B_TRU_F")[n]
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    live._make_backdrop(bpy.context, coll, "My Corvette", {})
    handle = live.backdrop_empty(coll)
    S = live.FilmShip(bpy.context, coll, 24)
    ok("a corvette .blend: its nose is found from the cockpit's and thrusters' part IDs", S.sure and S.nose.y > 0.99, S.nose)
    gear = []
    parts = {o.name: o.matrix_world.copy() for o in bpy.data.objects if "ObjectID" in o}
    home_ship = handle.matrix_world.copy()
    info = make("he runs to the corvette, gets in and it takes off")
    F = walk_through(info)
    ok("…it flies by its handle", (F[-1]["ship"].translation - home_ship.translation).length > 60)
    ok("…and not one of its parts is moved or animated", all(same(bpy.data.objects[n].matrix_world, m) and bpy.data.objects[n].animation_data is None for n, m in parts.items()) and len(parts) == 4)

    # ---- the game's own moves (owner 2026-12-17), as DryDock sends them: made-up clips on the stand-in's own joints
    import http.server, json, threading, urllib.parse
    for k, v in live.FILM_MOVES.items():
        st = live.film_read("he " + v[0])["steps"]
        got = st and (st[0].get("move") or live.FILM_POSE_MOVES.get(st[0].get("pose")))
        ok("the menu's words are read back: %s" % v[0], got == k, st)
    for t, do in (("he uses a jetpack", "jetpack"), ("he sprints to the ship", "run"), ("he sits down, then gets up", "wait"), ("the ship takes off", "takeoff"), ("he gets in", "board")):
        st = live.film_read(t)["steps"]
        ok("“%s” is read" % t, st and st[-1]["do"] == do, st)
    rest = {b.name: (b.parent.matrix_local.inverted() @ b.matrix_local if b.parent else b.matrix_local.copy()) for b in arm.data.bones}
    side = live.body_frame(arm)
    across = (arm.matrix_world.to_3x3().inverted() @ side[2].cross(side[0])).normalized()

    def clip(name):
        """Frames for the stand-in: a walk that swings the legs, a turn that counts the ground back, or a raised arm."""
        n, js = 61, {}
        turning = {"turn_on_spot/0h_turn_on_spot_left": -60, "turn_on_spot/0h_turn_on_spot_right": 60, "turn_on_spot/0h_turn_on_spot_left_120": -120, "turn_on_spot/0h_turn_on_spot_right_120": 120}.get(name, 0)
        for b, M in rest.items():
            rs, ts = [], []
            for i in range(n):
                t, q, p = i / (n - 1), M.to_quaternion(), M.to_translation()
                swing = 0.0
                if "locomotion" in name and b in ("l_leg_Hip", "r_leg_Hip"):
                    swing = 0.5 * math.cos(2 * math.pi * t) * (1 if b[0] == "l" else -1)
                elif "locomotion" in name and b in ("l_leg_Knee", "r_leg_Knee"):      # the foot that comes forward is lifted
                    swing = 0.9 * max(0.0, math.sin(2 * math.pi * t) * (1 if b[0] == "l" else -1) * KNEE)
                elif "emotes" in name and b == "r_arm_Shoulder":
                    swing = 1.2 * math.sin(math.pi * t)
                if swing:
                    ax = (arm.data.bones[b].matrix_local.to_3x3().inverted() @ across).normalized()
                    q = q @ Quaternion(ax, swing)
                if b == "head_Top" and "locomotion" in name:
                    p = p + Vector((0.0, 0.0, 0.1))
                if b == "ROOT" and "sit" in name:
                    up_ = arm.matrix_world.to_3x3() @ (arm.data.bones[b].parent.matrix_local.to_3x3() if arm.data.bones[b].parent else Matrix.Identity(3))
                    p = p - up_.inverted() @ Vector((0, 0, 0.5 * min(1.0, t * 2) if "into" in name else 0.5))
                rs.append([q.x, q.y, q.z, q.w])
                ts.append(list(p))
            js[b] = {"r": rs, "t": ts}
        js["Trajectory"] = {"r": [[0, 0, 0, 1]], "t": [[0, 0, 0]]}
        if turning:
            js["Trajectory"]["r"] = [[0, math.sin(math.radians(turning * i / (n - 1)) / 2), 0, math.cos(math.radians(turning * i / (n - 1)) / 2)] for i in range(n)]
        return {"fps": 60, "frames": n, "joints": js}
    KNEE = 1
    asked = []
    ready = {n: clip(n) for n in set(live.FILM_CLIPS.values()) | {x for v in live.FILM_MOVES.values() for x in v[2:4] if x}}

    class Drydock(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            names = urllib.parse.parse_qs(u.query).get("names", [""])[0].split(",")
            asked.append((u.path, self.headers.get("X-Live-Token"), names))
            body_ = json.dumps({"clips": {n: ready[n] for n in names if n in ready}, "missing": []}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body_)

        def log_message(self, *a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Drydock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = live.editor_address
    info = make("he walks 4 meters then laughs")
    ok("without DryDock: made-up moves, a move that's only the game's is left out, and both are said", info and not info.get("game") and len(info["steps"]) == 1 and any("DryDock isn't open" in n for n in info["notes"]) and any("left out" in n for n in info["notes"]), info and info["notes"])
    live.editor_address = lambda: ("http://127.0.0.1:%d/api/live/build" % server.server_port, "tok")
    info = make("he walks 9 meters, turns around, waves, then sits down, gets up and runs 6 meters")
    ok("with it: asked once, with the token, and every step is there", len(asked) == 1 and asked[0][0] == "/api/live/anims" and asked[0][1] == "tok" and len(info["steps"]) == 6 and info.get("game") and not info["notes"], (len(asked), info["notes"], [s["say"] for s in info["steps"]]))
    F = walk_through(info)
    w_, t_, wave, sit, up_, run = info["steps"]
    q = F[w_["b"] - 12]
    scene.frame_set(q["f"])
    ok("the head's own shift is written", (arm.pose.bones["head_Top"].location - Vector((0, 0, 0))).length > 0.05, arm.pose.bones["head_Top"].location[:])
    ok("no joint range holds the game's move back", all(c.mute for pb in arm.pose.bones for c in pb.constraints if c.name == live.NATURAL))
    moved = [(b["pos"] - a["pos"]).xy.length * 24 for a, b in zip(F[w_["a"] + 20:w_["b"] - 30], F[w_["a"] + 21:w_["b"] - 29])]
    slid = [(b[n] - a[n]).xy.length for a, b in zip(F[w_["a"] + 20:w_["b"] - 30], F[w_["a"] + 21:w_["b"] - 29]) for n in ("l_leg_Ball", "r_leg_Ball") if a[n].z < 0.05 and b[n].z < 0.05]
    ok("he goes as fast as the feet of the game's walk do", moved and min(moved) > 0.5 and (not slid or sorted(slid)[len(slid) // 2] < 0.05), (moved[:3], sorted(slid)[::4]))
    ok("he ends the turn facing the other way", F[t_["b"] - 1]["fwd"].dot(F[w_["a"] + 2]["fwd"]) < -0.99, F[t_["b"] - 1]["fwd"])
    ok("sitting is lower, getting up is not", F[sit["b"] - 5]["ROOT"].z < F[0]["ROOT"].z - 0.05 and F[up_["b"] - 1]["ROOT"].z > F[0]["ROOT"].z - 0.1, (F[sit["b"] - 5]["ROOT"].z, F[up_["b"] - 1]["ROOT"].z))
    make("he laughs")
    ok("what was fetched is kept: only the new one is asked for", len(asked) == 2 and asked[1][2] == ["emotes/0h_emote_laugh"], asked[-1])
    for t in ("he sneaks 3 meters, jumps, uses his jetpack and faints", "he runs to the corvette, gets in and it takes off", "he drops from the sky in a superhero landing then dances for 2 seconds",
              "he walks 3 meters, turns to the camera and fires twice"):
        ok("works: " + t, make(t) is not None)
    bpy.ops.harmonious.film_clear()
    ok("Clear: the joint ranges are back and no joint is left shifted", any(not c.mute for pb in arm.pose.bones for c in pb.constraints if c.name == live.NATURAL) and all(pb.location.length < 1e-6 for pb in arm.pose.bones if pb.name != "ROOT"))
    scene.harmonious_film_text = ""
    bpy.ops.harmonious.film_add(text="waves")
    bpy.ops.harmonious.film_add(text="laughs")
    ok("the menu adds to the words", scene.harmonious_film_text == "He waves, then laughs", scene.harmonious_film_text)
    live.editor_address = address
    live._GAME_CLIPS.clear()
    server.shutdown()

    # a failure halfway leaves nothing behind
    real = live.film_camera

    def broken(*a, **k):
        raise ValueError("test")
    live.film_camera = broken
    bpy.ops.harmonious.film_clear()
    was = arm.matrix_world.copy()
    try:
        bpy.ops.harmonious.film_make()
    except RuntimeError:
        pass
    live.film_camera = real
    ok("a failure halfway puts the scene back", live.FILM not in scene and same(arm.matrix_world, was) and not any(a.get(live.FILM_TAG) for a in bpy.data.actions))

    # panels draw
    class Fake:
        def __getattr__(self, n):
            if n in ("row", "column", "box", "grid_flow", "split"):
                return lambda *a, **k: Fake()
            if n in ("label", "prop", "separator", "menu", "template_icon", "prop_search"):
                return lambda *a, **k: None
            if n == "operator":
                return lambda *a, **k: Fake()
            return None
    make("he waves and juggles bananas")

    class Me:
        layout = Fake()
    live.HARMONIOUS_PT_film.draw(Me(), bpy.context)
    ok("the panel draws", True)
    live.unregister()
    live.register()
    ok("the add-on switches off and on again", hasattr(bpy.types.Scene, "harmonious_film_text"))
    print("ALL PASS" if not fails else "FAILED: " + "; ".join(fails))
    sys.exit(1 if fails else 0)
