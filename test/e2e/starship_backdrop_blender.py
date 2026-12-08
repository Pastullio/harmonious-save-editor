# Add a starship (add-on 1.39.0, owner 2026-12-08, a player: "can I also import ships? … interceptors or exotic
# ships"): DryDock serves a save's starship as a textured .glb (/api/live/starship?i=), and the add-on brings it in as a
# backdrop like a corvette .blend: "<name> parts" left out of the view, "<name> model" drawn by one empty, placed
# behind the traveller. Also checks a .blend backdrop still comes in the same way (they share _make_backdrop).
# A stand-in ship and a stand-in DryDock, no game files.
# Usage: <python with bpy> test/e2e/starship_backdrop_blender.py <scratch dir>
import json, os, sys, threading, http.server, traceback
import bpy

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "desktop", "addon"))
import harmonious_live_link as live

out = sys.argv[-1]
os.makedirs(out, exist_ok=True)
fails = []


def ok(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond:
        fails.append(name)


live.register()
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)

# a stand-in starship: a hull and two wings, written as the .glb DryDock would send
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 1)); hull = bpy.context.active_object; hull.scale = (1, 4, 0.6); hull.name = "Hull"
bpy.ops.mesh.primitive_cube_add(size=1, location=(2, 0, 1)); w1 = bpy.context.active_object; w1.scale = (3, 1, 0.1); w1.name = "Wing L"
bpy.ops.mesh.primitive_cube_add(size=1, location=(-2, 0, 1)); w2 = bpy.context.active_object; w2.scale = (3, 1, 0.1); w2.name = "Wing R"


def painted(rgb):
    """The ship's hull in one painted picture (as DryDock's layered textures come), exported as a .glb."""
    img = bpy.data.images.new("paint", 8, 8)
    img.pixels = list(rgb) * 64
    mat = bpy.data.materials.get("Hull_Mat") or bpy.data.materials.new("Hull_Mat")
    mat.use_nodes = True
    nt = mat.node_tree
    for n in [n for n in nt.nodes if n.type == "TEX_IMAGE"]:
        nt.nodes.remove(n)
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.links.new(tex.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
    hull.data.materials.clear()
    hull.data.materials.append(mat)
    path = os.path.join(out, "ship-%d%d%d.glb" % tuple(int(v) for v in rgb[:3]))
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB")
    return open(path, "rb").read()


data = painted((1, 0, 0, 1))    # as it came: red
blue = painted((0, 0, 1, 1))    # as DryDock repaints it
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "corvette.blend"))   # empty scene: used below as a .blend backdrop
bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 1)); bpy.context.active_object.name = "Corvette hull"
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "corvette.blend"))
bpy.ops.wm.read_homefile(use_empty=True)
live.register() if not hasattr(bpy.types.Scene, "harmonious_ship") else None


# a stand-in DryDock: the check-in lists the save's starships, /api/live/starship serves one
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if self.headers.get("X-Live-Token") != "tok":
            self.send_response(403); self.end_headers(); return
        if self.path.startswith("/api/live/starship/ref"):
            self.send_response(200); self.end_headers()
            self.wfile.write(json.dumps({"ref": {"name": "Sentinel Interceptor", "scene": "models/common/spacecraft/s.scene.mbin", "seed": "0x1",
                                                 "picks": {}, "look": {"c": [{"p": "Rock", "a": "Primary", "c": [0.5, 0.5, 0.5, 1]}], "t": []}},
                                         "colours": [{"p": "Paint", "a": "Primary", "name": "Paint", "rgb": [1, 0, 0]},
                                                     {"p": "Rock", "a": "Primary", "name": "Metal", "rgb": [0.5, 0.5, 0.5]}],
                                         "palette": "SHIP", "swatches": [{"name": "Red", "rgb": [1, 0, 0]}, {"name": "Blue", "rgb": [0, 0, 1]},
                                                                         {"name": "Grey", "rgb": [0.5, 0.5, 0.5]}]}).encode())
            return
        if self.path.startswith("/api/live/starship"):
            q = dict(x.split("=") for x in self.path.split("?")[1].split("&"))
            SEEN.append(q.get("from"))
            i = int(q["i"])
            if (q.get("from"), i) not in (("save", 1), ("dock", 0), ("send", 7)):
                self.send_response(404); self.end_headers(); self.wfile.write(b"no such ship"); return
            self.send_response(200); self.send_header("Content-Type", "model/gltf-binary"); self.end_headers(); self.wfile.write(data)
            return
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"armed": False, "ships": ["Old Hauler", "Sentinel Interceptor"]}).encode())


    def do_POST(self):
        if self.headers.get("X-Live-Token") != "tok" or self.path != "/api/live/starship/paint":
            self.send_response(403); self.end_headers(); return
        PAINTED.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200); self.send_header("Content-Type", "model/gltf-binary"); self.end_headers(); self.wfile.write(blue)


SEEN, PAINTED = [], []
srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
live.editor_address = lambda: ("http://127.0.0.1:%d/api/live/build" % srv.server_port, "tok")
live.LINK["ships"] = ["Old Hauler", "Sentinel Interceptor"]
live.LINK["dock"] = ["Stored Explorer (Explorer)"]

scene = bpy.context.scene
items = [x[1] for x in live.ship_items(scene, bpy.context)]
ok("the Backdrop box lists the save's starships", items == ["Old Hauler", "Sentinel Interceptor"])
scene.harmonious_ship = "1"
r = bpy.ops.harmonious.add_starship()
holder = bpy.data.collections.get("Sentinel Interceptor")
empty = bpy.data.objects.get("Sentinel Interceptor (move me)")
ok("Add brings the starship in as a backdrop", r == {"FINISHED"} and holder is not None and holder.get(live.BACKDROP) == "starship:Sentinel Interceptor")
# add-on 1.42.0 (owner 2026-12-08: each ship showed twice, and "I can't change or move any of the parts"): a starship
# comes in as its own objects, each part its own, hung on one empty; nothing instanced, so nothing shows twice
import mathutils
meshes = [o for o in holder.all_objects if o.type == "MESH"]
ok("…as its own parts (three here), each one a single object you can click and move",
   len(meshes) == 3 and len([o for o in bpy.data.objects if o.type == "MESH"]) == 3 and all(o.visible_get() for o in meshes))
ok("…all hung on one empty to move the whole ship by, with no collection instance",
   empty is not None and empty.instance_type != "COLLECTION" and all(o in empty.children_recursive for o in meshes)
   and not any(o.instance_type == "COLLECTION" for o in bpy.data.objects))
bpy.context.view_layer.update()
low = min((o.matrix_world @ mathutils.Vector(c)).z for o in meshes for c in o.bound_box)
ok("…standing on the floor where its empty is", abs(low - empty.matrix_world.translation.z) < 1e-3)
z0 = meshes[0].matrix_world.translation.copy()
empty.location.x += 5
bpy.context.view_layer.update()
ok("…and moving the empty moves the ship", abs((meshes[0].matrix_world.translation - z0).x - 5) < 1e-4)
empty.location.x -= 5
ok("it shows in the backdrop list", holder in live.backdrops())

scene.harmonious_ship = "0"
try:
    r2 = bpy.ops.harmonious.add_starship()
except RuntimeError as error:   # a reported error raises when run from a script
    r2 = {"CANCELLED"} if "no such ship" in str(error) else {str(error)}
ok("a ship DryDock can't make says so and adds nothing", r2 == {"CANCELLED"} and bpy.data.collections.get("Old Hauler") is None)

h2, n2 = live.add_blend(bpy.context, os.path.join(out, "corvette.blend"))
ok("a corvette .blend still comes in the same way", h2.get(live.BACKDROP).endswith("corvette.blend") and n2 >= 1 and bpy.data.objects.get("corvette (move me)") is not None)
parts_lc = [x for lc in bpy.context.view_layer.layer_collection.children if lc.collection == h2 for x in lc.children]
ok("…its parts left out of the view (only its empty draws them)", parts_lc and all(x.exclude for x in parts_lc))
for x in parts_lc:
    x.exclude = False   # as in the owner's Blender, where they came out ticked and every ship showed twice
live.adopt_timer()
ok("…and left out again when they show (no build drawn twice)", all(x.exclude for x in parts_lc))

# Dock Yard ships (add-on 1.40.0, owner 2026-12-08): a second list with the newest version of each, and one version
# the Dock Yard's Send to Blender picked, handed over by the check-in
ok("the Dock Yard list shows its starships", [x[1] for x in live.dock_items(scene, bpy.context)] == ["Stored Explorer (Explorer)"])
scene.harmonious_dock_ship = "0"
r3 = bpy.ops.harmonious.add_starship(source="DOCK")
ok("Add from the Dock Yard asks DryDock for that list's ship", r3 == {"FINISHED"} and SEEN[-1] == "dock" and bpy.data.collections.get("Stored Explorer (Explorer)") is not None)
live.LINK["sent_name"] = "Old Explorer"
r4 = bpy.ops.harmonious.add_starship(source="SEND", send_id=7)
ok("a version sent from the Dock Yard comes in under its name", r4 == {"FINISHED"} and SEEN[-1] == "send" and bpy.data.objects.get("Old Explorer (move me)") is not None)
live.LINK["ship_want"] = {"id": 7, "name": "Old Explorer"}
live.link_timer()
ok("the check-in's hand-off brings that version in once", live.LINK["ship_want"] is None and len([o for o in bpy.data.objects if o.name.startswith("Old Explorer (move me)")]) == 2)

# Colours (add-on 1.41.0, owner 2026-12-08: "Is there a way to change the color in Blender?"): the backdrop keeps
# what it is and its colours; a change asks DryDock to repaint it and the new pictures go into its own materials
import time
holder = bpy.data.collections.get("Sentinel Interceptor")
ok("a starship backdrop keeps what it is and its colours", holder.get(live.SHIP_REF) and len(json.loads(holder[live.SHIP_COLS])) == 2)
r5 = bpy.ops.harmonious.ship_colours(name=holder.name, action="OPEN")
cols = scene.harmonious_ship_colours
ok("the colour button opens its colours, named as DryDock names them", r5 == {"FINISHED"} and scene.harmonious_colour_ship == holder.name
   and [x.label for x in cols] == ["Paint", "Metal"] and tuple(round(v, 3) for v in cols[0].colour) == (1, 0, 0))


def pixel(h):
    mats = {s.material for o in h.all_objects if o.type == "MESH" for s in o.material_slots if s.material}
    m = next(m for m in mats if m.name.startswith("Hull_Mat"))
    return tuple(round(v, 2) for v in live._colour_node(m).image.pixels[:3])


ok("…the ship starts red", pixel(holder) == (1, 0, 0))
other = bpy.data.collections.get("Stored Explorer (Explorer)")
cols[0].colour = (0, 0, 1)
for _ in range(100):
    if live.paint_timer() is None:
        break
    time.sleep(0.1)
sent = PAINTED[-1]["ref"] if PAINTED else {}
ok("a changed colour asks DryDock to repaint it once, with that colour and the ship's other colours kept",
   len(PAINTED) == 1 and sent.get("scene", "").endswith("s.scene.mbin")
   and {"p": "Paint", "a": "Primary", "c": [0.0, 0.0, 1.0, 1.0]} in sent["look"]["c"] and {"p": "Rock", "a": "Primary", "c": [0.5, 0.5, 0.5, 1.0]} in sent["look"]["c"])
ok("…and the new picture goes into this ship's own material", pixel(holder) == (0, 0, 1))
ok("…other ships keep theirs", other is None or pixel(other) == (1, 0, 0))
ok("…and it remembers the new colour", json.loads(holder[live.SHIP_COLS])[0]["rgb"] == [0.0, 0.0, 1.0])
bpy.ops.harmonious.ship_colours(name=holder.name, action="RESET")
for _ in range(100):
    if live.paint_timer() is None:
        break
    time.sleep(0.1)
ok("Put back its own colours asks for the colours it came in with", len(PAINTED) == 2 and {"p": "Paint", "a": "Primary", "c": [1.0, 0.0, 0.0, 1.0]} in PAINTED[-1]["ref"]["look"]["c"]
   and tuple(round(v, 3) for v in scene.harmonious_ship_colours[0].colour) == (1, 0, 0))


class Lay:   # draws the panel into text, to see the box is there
    def __init__(self, out): self.out = out
    def __getattr__(self, k): return lambda *a, **kw: Lay(self.out)
    def label(self, text="", **kw): self.out.append(text)
    def operator(self, idname, text="", **kw):
        self.out.append(text or idname)
        return type("P", (), {})()
    def prop(self, *a, **kw): self.out.append("prop")


lines = []
try:
    live.HARMONIOUS_PT_scene.draw(type("Pnl", (), {"layout": Lay(lines)})(), bpy.context)   # the backdrop list is in Your scene (add-on 1.43.0)
except Exception:
    traceback.print_exc()
ok("the Backdrop box shows the colours under the ship", "Colours" in lines and "Put back its own colours" in lines)
ok("the colour box can send them to DryDock", "Send colours to DryDock (for the game)" in lines)
# Only the game's own colours (owner 2026-12-08: the game showed Blender's free colours as its nearest swatch)
ok("the backdrop keeps the game's swatches DryDock sent", [x["name"] for x in live.ship_swatches(holder)] == ["Red", "Blue", "Grey"])
ok("the colour box offers the swatches, not a colour wheel", lines.count("harmonious.ship_swatch") == 3 * len(scene.harmonious_ship_colours)
   and "prop" not in lines and "Only the game's own colours" in lines)
n0 = len(PAINTED)
r6 = bpy.ops.harmonious.ship_swatch(i=0, k=1)
for _ in range(100):
    if live.paint_timer() is None:
        break
    time.sleep(0.1)
ok("a swatch paints that colour and repaints the ship", r6 == {"FINISHED"} and json.loads(holder[live.SHIP_COLS])[0]["rgb"] == [0.0, 0.0, 1.0]
   and len(PAINTED) == n0 + 1 and pixel(holder) == (0, 0, 1))
ok("a swatch outside the list does nothing", bpy.ops.harmonious.ship_swatch(i=0, k=9) == {"CANCELLED"})
png = live._png([0.2, 0.4, 0.6], 8)
ok("swatch pictures are real PNGs", png.startswith(b"\x89PNG") and b"IEND" in png)
ok("nearest swatch", live.nearest_swatch([0.9, 0.1, 0.1], live.ship_swatches(holder))[0] == 0)
holder[live.SHIP_SW] = "[]"
lines = []
live.HARMONIOUS_PT_scene.draw(type("Pnl", (), {"layout": Lay(lines)})(), bpy.context)
ok("without swatches (an older DryDock) the colour wheel stays", "prop" in lines and "harmonious.ship_swatch" not in lines)

print("ALL PASS" if not fails else "FAILED: " + "; ".join(fails), flush=True)
os._exit(1 if fails else 0)   # the add-on's link thread would keep Python running
