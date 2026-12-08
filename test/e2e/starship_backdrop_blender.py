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
glb = os.path.join(out, "ship.glb")
bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB")
data = open(glb, "rb").read()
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


SEEN = []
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
model = bpy.data.collections.get("Sentinel Interceptor model")
empty = bpy.data.objects.get("Sentinel Interceptor (move me)")
ok("Add brings the starship in as a backdrop", r == {"FINISHED"} and holder is not None and holder.get(live.BACKDROP) == "starship:Sentinel Interceptor")
ok("…its parts in one model, drawn by one empty to move it by", model is not None and len([o for o in model.all_objects if o.type == "MESH"]) == 3
   and empty is not None and empty.instance_type == "COLLECTION" and empty.instance_collection == model)
parts_lc = [x for lc in bpy.context.view_layer.layer_collection.children if lc.collection == holder for x in lc.children]
ok("…the parts themselves left out of the view (only the empty draws them)", parts_lc and all(x.exclude for x in parts_lc))
ok("…standing on the floor", abs(model.instance_offset[2] - min((o.matrix_world @ __import__("mathutils").Vector(c)).z for o in model.all_objects if o.type == "MESH" for c in o.bound_box)) < 1e-3)
ok("it shows in the backdrop list", holder in live.backdrops())

scene.harmonious_ship = "0"
try:
    r2 = bpy.ops.harmonious.add_starship()
except RuntimeError as error:   # a reported error raises when run from a script
    r2 = {"CANCELLED"} if "no such ship" in str(error) else {str(error)}
ok("a ship DryDock can't make says so and adds nothing", r2 == {"CANCELLED"} and bpy.data.collections.get("Old Hauler") is None)

h2, n2 = live.add_blend(bpy.context, os.path.join(out, "corvette.blend"))
ok("a corvette .blend still comes in the same way", h2.get(live.BACKDROP).endswith("corvette.blend") and n2 >= 1 and bpy.data.objects.get("corvette (move me)") is not None)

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

print("ALL PASS" if not fails else "FAILED: " + "; ".join(fails), flush=True)
os._exit(1 if fails else 0)   # the add-on's link thread would keep Python running
