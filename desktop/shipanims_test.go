package main

import (
	"encoding/binary"
	"encoding/json"
	"math"
	"os"
	"testing"
)

// a made-up gear: a joint LGRoot turning 90° about X over the clip, a mesh under it that the clip moves in the scene
// root's space, as the game's gear meshes are (shipanims.go)
func fakeGearAnims() *sceneAnims {
	turn := func(deg float64) []float32 {
		s, c := math.Sin(deg*math.Pi/360), math.Cos(deg*math.Pi/360)
		return []float32{float32(s), 0, 0, float32(c)}
	}
	up := &animClip{Frames: 3, FPS: animFPS, Nodes: []animTrack{
		{N: "LGRoot", R: append(append(turn(0), turn(45)...), turn(90)...), T: []float32{0, 2, 0}},
		{N: "Wheel", R: turn(0), T: []float32{0, 0, 0, 0, 0.5, 0, 0, 1, 0}},
	}}
	down := &animClip{Frames: 3, FPS: animFPS, Nodes: []animTrack{
		{N: "LGRoot", R: append(append(turn(90), turn(45)...), turn(0)...), T: []float32{0, 2, 0}},
		{N: "Wheel", R: turn(0), T: []float32{0, 1, 0, 0, 0.5, 0, 0, 0, 0}},
	}}
	a := &sceneAnims{nodes: map[string]bool{"LGRoot": true, "Wheel": true}}
	a.clips = []shipClip{{name: "Gear down", clip: down, byNode: trackMap(down)}, {name: "Gear up", clip: up, byNode: trackMap(up)}}
	a.rest, a.restF = trackMap(up), 0
	return a
}

func TestShipAnimDeltas(t *testing.T) {
	root := &sceneNode{Name: "ROOT", Type: "MODEL"}
	joint := &sceneNode{Name: "LGRoot", Type: "JOINT", T: [9]float32{0, 90, 0, 1, 1, 1, 0, 2, 0}} // the scene's angle disagrees: ignored
	tip := &sceneNode{Name: "Tip", Type: "MESH"}
	wheel := &sceneNode{Name: "Wheel", Type: "MESH", T: [9]float32{0, 0, 90, 1, 1, 1, 5, 5, 5}}
	c := &animCtx{a: fakeGearAnims(), parent: identity()}
	near := func(a, b float64) bool { return math.Abs(a-b) < 1e-3 }
	// a mesh under the joint turns with it, at the joint
	pa, rest, ok := c.animFor([]*sceneNode{root, joint, tip})
	if !ok || pa.node != "LGRoot" || !near(rest[7], 2) || len(pa.clips) != 2 {
		t.Fatalf("joint piece: %v %+v", ok, pa)
	}
	upEnd := pa.deltas[1][2] // Gear up, last frame: 90° about X round (0, 2, 0)
	if !near(upEnd[5], 0) || !near(upEnd[6], -1) || !near(upEnd[9], 1) {
		t.Errorf("not a quarter turn about X: %v", upEnd)
	}
	if p := [3]float64{upEnd[1]*2 + upEnd[3], upEnd[5]*2 + upEnd[7], upEnd[9]*2 + upEnd[11]}; !near(p[0], 0) || !near(p[1], 2) || !near(p[2], 0) {
		t.Errorf("the pivot moved: %v", p)
	}
	if d := pa.deltas[1][0]; !near(d[0], 1) || !near(d[5], 1) || !near(d[3], 0) {
		t.Errorf("the rest frame isn't still: %v", d)
	}
	// a mesh the clip names moves in the root's space, not through its parents
	pw, _, ok := c.animFor([]*sceneNode{root, joint, wheel})
	if !ok || pw.node != "Wheel" {
		t.Fatalf("wheel: %v %+v", ok, pw)
	}
	if d := pw.deltas[1][2]; !near(d[7], 1) || !near(d[3], 0) || !near(d[5], 1) {
		t.Errorf("the wheel should rise 1 m with no turn: %v", d)
	}
	if _, _, ok := c.animFor([]*sceneNode{root, &sceneNode{Name: "Hull", Type: "MESH"}}); ok {
		t.Error("an unmoved part got a clip")
	}
	if q := quatOf(upEnd); !near(math.Abs(q[0]), math.Sqrt(0.5)) || !near(math.Abs(q[3]), math.Sqrt(0.5)) {
		t.Errorf("quatOf %v", q)
	}

	// the .glb carries one animation per clip, each animated piece on a node of its own with a place and turn
	quad := &meshStream{pos: []float32{0, 0, 0, 1, 0, 0, 0, 1, 0}, idx: []uint32{0, 1, 2}}
	hull := meshPart{name: "hull", material: "hull.material.mbin", s: quad, m: identity(), piece: "Hull"}
	piv := [3]float64{0, 2, 0}
	leg := meshPart{name: "leg", material: "leg.material.mbin", s: quad, m: identity(), piece: "Landing Gear LGRoot", pivot: &piv, anim: pa}
	b, err := writeGLB("Test ship", []meshPart{hull, leg}, nil, nil, false, nil)
	if err != nil {
		t.Fatal(err)
	}
	n := binary.LittleEndian.Uint32(b[12:])
	var doc struct {
		Nodes []struct {
			Name        string    `json:"name"`
			Translation []float64 `json:"translation"`
			Matrix      []float64 `json:"matrix"`
		} `json:"nodes"`
		Animations []struct {
			Name     string `json:"name"`
			Channels []struct {
				Target struct {
					Node int    `json:"node"`
					Path string `json:"path"`
				} `json:"target"`
			} `json:"channels"`
		} `json:"animations"`
	}
	if err := json.Unmarshal(b[20:20+n], &doc); err != nil {
		t.Fatal(err)
	}
	if len(doc.Animations) != 2 || doc.Animations[0].Name != "Gear down" || doc.Animations[1].Name != "Gear up" || len(doc.Animations[0].Channels) != 2 {
		t.Fatalf("animations: %+v", doc.Animations)
	}
	nd := doc.Nodes[doc.Animations[1].Channels[0].Target.Node]
	if nd.Name != "Test ship Landing Gear LGRoot" || len(nd.Translation) != 3 || nd.Translation[1] != 2 || nd.Matrix != nil {
		t.Errorf("animated node: %+v", nd)
	}
	if p := os.Getenv("HSE_GEAR_GLB"); p != "" { // for test/e2e/ship_gear_blender.py
		os.WriteFile(p, b, 0o644)
	}
}
