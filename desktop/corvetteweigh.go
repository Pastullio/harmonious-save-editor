package main

// Build check's "Size and handling" and "Frame cost" (owner 2026-12-20: "which parts are causing the most slow down in
// speed and manoeuvrability"). The game gives corvette parts no weight: handling is damped by how big the build is
// (GcSpaceshipGlobals CorvetteMaxBoundsLimit, CorvetteSizeMaxTurnDamping, CorvetteBigness…, read here from this PC's
// own gcspaceshipglobals.global.mbin), so the page works out the build's size from the parts' boxes and names the parts
// that stretch it. Frame cost: the game's building-cost table (basebuildingcoststable.mbin, GcBaseBuildingCostsTable,
// the "Active 0" figure FuriousFurby's Asset Atlas shows; units undocumented, base parts only) and, for every part,
// the triangles its scene draws (LOD 0 BATCHCOUNT / 3 through references; a module's placement scene holds every
// variant, so it reads high).

import (
	"encoding/binary"
	"encoding/json"
	"io"
	"math"
	"net/http"
	"strconv"
	"strings"
	"sync"
)

const (
	spaceshipGlobalsGUID = 0x99B720C50CBA570C
	costsTableGUID       = 0xE3874E520602845A
	costsTableFile       = "metadata/reality/tables/basebuildingcoststable.mbin"
)

type corvetteHandling struct {
	MaxBounds          float64 `json:"maxBounds"`          // CorvetteMaxBoundsLimit (0x13B4)
	MaxTurnDamping     float64 `json:"maxTurnDamping"`     // CorvetteSizeMaxTurnDamping (0x13BC)
	BignessLanding     float64 `json:"bignessLanding"`     // CorvetteBignessLandingMultiplier (0x1390)
	BignessLandingTurn float64 `json:"bignessLandingTurn"` // CorvetteBignessLandingTurnMultiplier (0x1394)
}

type partWeight struct {
	Tris   int      `json:"tris"`
	Meshes int      `json:"meshes"`
	Cost   *float64 `json:"cost,omitempty"`  // Active0AverageFrameTimeCost
	Nodes  int      `json:"nodes,omitempty"` // ActiveTotalNodes
}

var weighCache = struct {
	sync.Mutex
	at       string
	handling *corvetteHandling
	costs    map[string][2]float64
	scenes   map[string][2]int
	read     bool
}{}

// globalsFile: the archive path of a globals file, found by its name wherever it sits
func globalsFile(name string) string {
	for _, f := range allGameFiles() {
		if n := normGamePath(f); strings.HasSuffix(n, name) {
			return n
		}
	}
	return ""
}

func parseCorvetteHandling(b []byte) *corvetteHandling {
	if _, err := openMbin(b, spaceshipGlobalsGUID, "gcspaceshipglobals.global.mbin"); err != nil || len(b) < 0x20+0x13C0 {
		return nil
	}
	f := func(o int) float64 { return float64(math.Float32frombits(binary.LittleEndian.Uint32(b[0x20+o:]))) }
	h := &corvetteHandling{MaxBounds: f(0x13B4), MaxTurnDamping: f(0x13BC), BignessLanding: f(0x1390), BignessLandingTurn: f(0x1394)}
	for _, v := range []float64{h.MaxBounds, h.MaxTurnDamping, h.BignessLanding, h.BignessLandingTurn} {
		if !sane(v) {
			return nil
		}
	}
	return h
}

// parseBuildingCosts: ID -> {Active0AverageFrameTimeCost, ActiveTotalNodes} (GcBaseBuildingEntryCosts, 0x30 each)
func parseBuildingCosts(b []byte) map[string][2]float64 {
	if _, err := openMbin(b, costsTableGUID, "basebuildingcoststable.mbin"); err != nil || len(b) < 0x30 {
		return nil
	}
	off := int64(binary.LittleEndian.Uint64(b[0x20:]))
	n := int(binary.LittleEndian.Uint32(b[0x28:]))
	base := 0x20 + int(off)
	if off <= 0 || n <= 0 || n > 100000 || base+n*0x30 > len(b) {
		return nil
	}
	out := map[string][2]float64{}
	for i := 0; i < n; i++ {
		e := b[base+i*0x30:]
		id := strings.ToUpper(strings.TrimRight(string(e[:0x10]), "\x00"))
		if k := strings.IndexByte(id, 0); k >= 0 {
			id = id[:k]
		}
		a0 := float64(math.Float32frombits(binary.LittleEndian.Uint32(e[0x10:])))
		nodes := float64(int32(binary.LittleEndian.Uint32(e[0x1C:])))
		if id == "" || !sane(a0) || a0 < 0 {
			continue
		}
		out[id] = [2]float64{a0, nodes}
	}
	return out
}

// sceneDraw: triangles and meshes the scene draws at full detail, through the scenes it pulls in
func sceneDraw(path string) (tris, meshes int) {
	var walk func(n *sceneNode, depth int)
	seen := map[*sceneNode]bool{}
	walk = func(n *sceneNode, depth int) {
		if n == nil || depth > 12 || seen[n] {
			return
		}
		seen[n] = true
		switch n.Type {
		case "MESH":
			if skipMaterial(n.Attrs["MATERIAL"]) {
				break
			}
			if l, ok := n.Attrs["LODLEVEL"]; ok && l != "0" {
				break
			}
			if c, err := strconv.Atoi(n.Attrs["BATCHCOUNT"]); err == nil && c > 0 && c < 1e8 {
				tris += c / 3
				meshes++
			}
		case "REFERENCE":
			if ref := n.Attrs["SCENEGRAPH"]; ref != "" && !skipReference(ref) {
				if s, err := loadScene(ref); err == nil {
					walk(s, depth+1)
				}
			}
		}
		for _, k := range n.Kids {
			walk(k, depth+1)
		}
	}
	if root, err := loadScene(path); err == nil {
		walk(root, 0)
	}
	return
}

func corvetteWeights(ids []string) (*corvetteHandling, map[string]partWeight) {
	scenes, _ := partScenes()
	weighCache.Lock()
	defer weighCache.Unlock()
	if banks := gameBanks(); !weighCache.read || weighCache.at != banks {
		weighCache.at, weighCache.read, weighCache.scenes = banks, true, map[string][2]int{}
		weighCache.handling, weighCache.costs = nil, nil
		if p := globalsFile("gcspaceshipglobals.global.mbin"); p != "" {
			if b, err := gameFile(p); err == nil {
				weighCache.handling = parseCorvetteHandling(b)
			}
		}
		if b, err := gameFile(costsTableFile); err == nil {
			weighCache.costs = parseBuildingCosts(b)
		}
	}
	upper := map[string]string{}
	for k, v := range scenes {
		upper[strings.ToUpper(strings.TrimPrefix(k, "^"))] = v
	}
	out := map[string]partWeight{}
	for _, raw := range ids {
		id := strings.ToUpper(strings.TrimPrefix(strings.TrimSpace(raw), "^"))
		if id == "" {
			continue
		}
		var w partWeight
		if sc := upper[id]; sc != "" {
			d, ok := weighCache.scenes[sc]
			if !ok {
				t, m := sceneDraw(sc)
				if strings.HasSuffix(normGamePath(sc), "_placement.scene.mbin") {
					t2, m2 := sceneDraw(strings.TrimSuffix(normGamePath(sc), "_placement.scene.mbin") + ".scene.mbin")
					t, m = t+t2, m+m2
				}
				d = [2]int{t, m}
				weighCache.scenes[sc] = d
			}
			w.Tris, w.Meshes = d[0], d[1]
		}
		if c, ok := weighCache.costs[id]; ok {
			v := c[0]
			w.Cost, w.Nodes = &v, int(c[1])
		}
		if w.Tris > 0 || w.Cost != nil {
			out[id] = w
		}
	}
	return weighCache.handling, out
}

// POST /api/model/corvette/weigh {"ids": [...]}: {handling, costs: bool, parts: {ID: {tris, meshes, cost, nodes}}}
func handleCorvetteWeigh(w http.ResponseWriter, r *http.Request) {
	var body struct {
		IDs []string `json:"ids"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 1<<20)).Decode(&body); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	if len(body.IDs) > 4000 {
		body.IDs = body.IDs[:4000]
	}
	if gameBanks() == "" {
		http.Error(w, "DryDock couldn't find No Man's Sky on this PC", http.StatusNotFound)
		return
	}
	h, parts := corvetteWeights(body.IDs)
	weighCache.Lock()
	hasCosts := len(weighCache.costs) > 0
	weighCache.Unlock()
	writeJSON(w, map[string]any{"handling": h, "costs": hasCosts, "parts": parts})
}
