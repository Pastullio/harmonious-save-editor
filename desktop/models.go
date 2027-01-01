package main

// Real ship and multi-tool models, read from the owner's own game files and turned into a plain
// triangle mesh for the page to draw. Nothing from the game is bundled.
//
// A model is a scene tree (SCENE.MBIN). Mesh nodes point at vertex and index streams in the matching
// GEOMETRY.DATA.MBIN.PC; REFERENCE nodes pull in other scenes (a cockpit, a set of wings). Procedural
// models offer alternatives as sibling nodes named "_Group_Option" (_Cockpit_A, _Cockpit_B, ...); exactly
// one option per group is drawn. Which option the game picks for a given seed is decided by game code
// that isn't in the files, so the page either lets the owner choose or picks a stable guess from the seed.

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"hash/fnv"
	"math"
	"net/http"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"
)

// ------------------------------------------------------------------ the game's archives, opened once

var (
	gameMu      sync.Mutex
	gamePakAt   string
	gamePaks    []*hgpak
	browserPaks []*hgpak // set by the browser build (wasm_js.go)
)

func openGamePaks() ([]*hgpak, error) {
	gameMu.Lock()
	defer gameMu.Unlock()
	if browserPaks != nil { // the browser build: the archives the person picked
		return browserPaks, nil
	}
	banks := gameBanks()
	if banks == "" {
		return nil, errors.New("No Man's Sky wasn't found")
	}
	if banks == gamePakAt && gamePaks != nil {
		return gamePaks, nil
	}
	for _, p := range gamePaks {
		p.Close()
	}
	gamePaks, gamePakAt = nil, banks
	names, _ := filepath.Glob(filepath.Join(banks, "*.pak"))
	sort.Strings(names)
	for _, n := range names {
		if p, err := openPak(n); err == nil {
			gamePaks = append(gamePaks, p)
		}
	}
	if len(gamePaks) == 0 {
		return nil, errors.New("the game's archives couldn't be read")
	}
	return gamePaks, nil
}

// lodZeroScene: the first LOD of a scene that only switches between LODs, by the game's two spellings
// (combatfrigate -> combatfrigatelod0, livingfrigate_proc -> livingfrigate_proc_lod0), or "" when there is none
func lodZeroScene(scene string) string {
	low := strings.ToLower(scene)
	if !strings.HasSuffix(low, ".scene.mbin") || strings.Contains(low, "lod0") {
		return ""
	}
	stem := scene[:len(scene)-len(".scene.mbin")]
	up := scene != low
	for _, suf := range []string{"lod0", "_lod0"} {
		if up {
			suf = strings.ToUpper(suf)
		}
		c := stem + suf + scene[len(stem):]
		if _, err := gameFile(c); err == nil {
			return c
		}
	}
	return ""
}

func gameFile(path string) ([]byte, error) {
	paks, err := openGamePaks()
	if err != nil {
		return nil, err
	}
	path = normGamePath(path)
	for _, name := range platformNames(path) {
		for _, p := range paks {
			if p.Has(name) {
				return p.Read(name)
			}
		}
	}
	return nil, fmt.Errorf("%s isn't in the game's archives", path)
}

// platformNames gives the names a game file can go under: the PC's archives end platform files in
// ".pc" (acca.geometry.mbin.pc), the Mac's in ".macos" (seen in a tester's report, 2026-11-24).
func platformNames(path string) []string {
	for _, end := range platformEnds {
		if stem := strings.TrimSuffix(path, end); stem != path {
			out := []string{path}
			for _, other := range platformEnds {
				if other != end {
					out = append(out, stem+other)
				}
			}
			return out
		}
	}
	return []string{path}
}

var platformEnds = []string{".pc", ".macos"}

// geomStem is a geometry path without its ".geometry.mbin" and platform ending.
func geomStem(path string) string {
	path = normGamePath(path)
	for _, end := range platformEnds {
		path = strings.TrimSuffix(path, end)
	}
	return strings.TrimSuffix(strings.TrimSuffix(path, ".geometry.data.mbin"), ".geometry.mbin")
}

func normGamePath(p string) string { return strings.ToLower(strings.ReplaceAll(p, `\`, "/")) }

// ------------------------------------------------------------------ scenes

type sceneNode struct {
	Name, Type string
	T          [9]float32 // rotation (degrees), scale, translation
	Attrs      map[string]string
	Kids       []*sceneNode
}

var (
	sceneMu    sync.Mutex
	sceneCache = map[string]*sceneNode{}
	geomCache  = map[string]*geomStreams{}
)

func loadScene(path string) (*sceneNode, error) {
	path = normGamePath(path)
	sceneMu.Lock()
	if s, ok := sceneCache[path]; ok {
		sceneMu.Unlock()
		return s, nil
	}
	sceneMu.Unlock()
	raw, err := gameFile(path)
	if err != nil {
		return nil, err
	}
	m, err := openMbin(raw, 0xAD96A863591F02D8, filepath.Base(path))
	if err != nil {
		return nil, err
	}
	var walk func(p, depth int) *sceneNode
	walk = func(p, depth int) *sceneNode {
		n := &sceneNode{Name: m.vstr(p + 0x30), Type: m.fstr(p+0x40, 0x10), Attrs: map[string]string{}}
		for i := 0; i < 9; i++ {
			n.T[i] = math.Float32frombits(uint32(m.i32(p + 0x50 + 4*i)))
		}
		a, c := m.list(p)
		for i := 0; i < c; i++ {
			e := a + i*0x20
			n.Attrs[m.fstr(e, 0x10)] = m.vstr(e + 0x10)
		}
		if depth < 64 {
			a, c = m.list(p + 0x10)
			for i := 0; i < c; i++ {
				n.Kids = append(n.Kids, walk(a+i*0x80, depth+1))
			}
		}
		return n
	}
	root := walk(0x20, 0)
	sceneMu.Lock()
	sceneCache[path] = root
	sceneMu.Unlock()
	return root, nil
}

type meshStream struct {
	pos []float32 // x, y, z per vertex
	idx []uint32
	// for the traveller export (traveller.go): u, v per vertex, and 4 bone slots per vertex (indices into the
	// mesh's run of the skin matrix layout, from FIRSTSKINMAT) with their weights; empty when the file has none
	uv      []float32
	bones   []uint8
	weights []float32
}

type geomStreams struct {
	byName, byHash map[string]*meshStream
	skinLayout     []int32       // SkinMatrixLayout: a mesh's bone slot (FIRSTSKINMAT + i) -> joint index
	invBind        [][16]float32 // JointBindings[j].InvBindMatrix, by joint index
}

// vertex element: where a semantic sits in a vertex layout (TkVertexElement, 12 bytes: Instancing, Type,
// Normalise, Offset, SemanticID, Size); semantics as the player's geometry has them: 0 position, 1 uv
// (position stream), 5 blend indices (4 bytes), 6 blend weights (half4)
type vtxElem struct{ typ, off, size int }

func vertexLayout(hm *mbin, at int) map[int]vtxElem {
	out := map[int]vtxElem{}
	a, n := hm.list(at)
	for i := 0; i < n && i < 16; i++ {
		e := a + i*12
		if !hm.ok(e, 12) {
			break
		}
		out[int(hm.u8(e+10))] = vtxElem{typ: int(hm.i32(e + 4)), off: int(hm.u8(e + 9)), size: int(hm.u8(e + 11))}
	}
	return out
}

// loadGeometry reads every mesh stream of a model's GEOMETRY.DATA.MBIN.PC.
func loadGeometry(geomPath string) (*geomStreams, error) {
	base := geomStem(geomPath)
	sceneMu.Lock()
	if g, ok := geomCache[base]; ok {
		sceneMu.Unlock()
		return g, nil
	}
	sceneMu.Unlock()
	head, err := gameFile(base + ".geometry.mbin.pc")
	if err != nil {
		return nil, err
	}
	hm, err := openMbin(head, 0xDA1F6CA99ADEF6A6, filepath.Base(base)+".geometry")
	if err != nil {
		return nil, err
	}
	stride := int(hm.i32(0x20 + 0x1C))
	if stride < 8 {
		stride = 16
	}
	posLay, vtxLay := vertexLayout(hm, 0x20), vertexLayout(hm, 0x20+0x20)
	vstride := int(hm.i32(0x20 + 0x20 + 0x1C))
	raw, err := gameFile(base + ".geometry.data.mbin.pc")
	if err != nil {
		return nil, err
	}
	m, err := openMbin(raw, 0xCCB46895A8B36313, filepath.Base(base)+".geometry.data")
	if err != nil {
		return nil, err
	}
	g := &geomStreams{byName: map[string]*meshStream{}, byHash: map[string]*meshStream{}}
	if la, ln := hm.list(0x20 + 0x130); ln > 0 && hm.ok(la, ln*4) {
		g.skinLayout = make([]int32, ln)
		for i := range g.skinLayout {
			g.skinLayout[i] = hm.i32(la + i*4)
		}
	}
	if ja, jn := hm.list(0x20 + 0x80); jn > 0 && hm.ok(ja, jn*0x68) {
		g.invBind = make([][16]float32, jn)
		for j := range g.invBind {
			for k := 0; k < 16; k++ {
				g.invBind[j][k] = math.Float32frombits(binary.LittleEndian.Uint32(hm.d[ja+j*0x68+k*4:]))
			}
		}
	}
	uvEl, hasUV := posLay[1]
	biEl, hasBI := vtxLay[5]
	bwEl, hasBW := vtxLay[6]
	a, n := m.list(0x20)
	for i := 0; i < n; i++ {
		e := a + i*0x48
		da, _ := m.list(e + 0x10)
		pa, _ := m.list(e + 0x20)
		hash := binary.LittleEndian.Uint64(m.d[e+0x30:])
		isz, vsz, psz := int(m.i32(e+0x38)), int(m.i32(e+0x3C)), int(m.i32(e+0x40))
		if !m.ok(pa, psz) || !m.ok(da, vsz+isz) || stride <= 0 {
			continue
		}
		s := &meshStream{}
		nv := psz / stride
		s.pos = make([]float32, 0, nv*3)
		for v := 0; v < nv; v++ {
			o := pa + v*stride
			for c := 0; c < 3; c++ {
				s.pos = append(s.pos, half(binary.LittleEndian.Uint16(m.d[o+2*c:])))
			}
		}
		if hasUV && uvEl.typ == 0x140B && uvEl.off+4 <= stride {
			s.uv = make([]float32, 0, nv*2)
			for v := 0; v < nv; v++ {
				o := pa + v*stride + uvEl.off
				s.uv = append(s.uv, half(binary.LittleEndian.Uint16(m.d[o:])), half(binary.LittleEndian.Uint16(m.d[o+2:])))
			}
		}
		if hasBI && hasBW && vstride > 0 && vsz >= nv*vstride && biEl.off+4 <= vstride {
			s.bones, s.weights = make([]uint8, nv*4), make([]float32, nv*4)
			for v := 0; v < nv; v++ {
				o := da + v*vstride
				copy(s.bones[v*4:v*4+4], m.d[o+biEl.off:o+biEl.off+4])
				for c := 0; c < 4; c++ {
					switch bwEl.typ {
					case 0x140B: // half
						s.weights[v*4+c] = half(binary.LittleEndian.Uint16(m.d[o+bwEl.off+2*c:]))
					case 0x1401: // byte
						s.weights[v*4+c] = float32(m.d[o+bwEl.off+c]) / 255
					}
				}
			}
		}
		ib := m.d[da+vsz : da+vsz+isz]
		// The width is per mesh: 16-bit whenever the mesh fits, even in files whose header says 32
		// (checked on every fighter, multi-tool, freighter and exocraft mesh).
		if nv <= 65536 {
			for k := 0; k+1 < len(ib); k += 2 {
				s.idx = append(s.idx, uint32(binary.LittleEndian.Uint16(ib[k:])))
			}
		} else {
			for k := 0; k+3 < len(ib); k += 4 {
				s.idx = append(s.idx, binary.LittleEndian.Uint32(ib[k:]))
			}
		}
		g.byName[strings.ToUpper(m.vstr(e))] = s
		g.byHash[strconv.FormatUint(hash, 10)] = s
	}
	sceneMu.Lock()
	geomCache[base] = g
	sceneMu.Unlock()
	return g, nil
}

func half(h uint16) float32 {
	sign := uint32(h>>15) << 31
	exp := int(h>>10) & 0x1F
	frac := uint32(h & 0x3FF)
	switch exp {
	case 0:
		if frac == 0 {
			return math.Float32frombits(sign)
		}
		f := float32(frac) / 1024 * float32(math.Pow(2, -14))
		if sign != 0 {
			return -f
		}
		return f
	case 31:
		return math.Float32frombits(sign | 0x7F800000 | frac<<13)
	}
	return math.Float32frombits(sign | uint32(exp-15+127)<<23 | frac<<13)
}

// ------------------------------------------------------------------ choices

var lodRe = regexp.MustCompile(`(?i)LOD(\d)`)

// optionOf splits "_B3Top_6xRARE" into group "_B3Top" and option "6"; mesh pieces named
// "_Mag1Clip_1Shape" or "_LSA1W_Shape2" belong to option 1 and 2.
func optionGroup(name string) string { g, _ := optionOf(name); return g }

func optionOf(name string) (string, string) {
	if lodRe.MatchString(name) { // "_NoseA_BaseLOD0": a level of detail, not a choice
		return "", ""
	}
	n := strings.ReplaceAll(name, "xRARE", "")
	i := strings.LastIndex(n, "_")
	if i <= 0 {
		return n, ""
	}
	g, tok := n[:i], n[i+1:]
	switch {
	case strings.HasPrefix(tok, "Shape"):
		tok = tok[5:]
	case strings.HasSuffix(tok, "Shape"):
		tok = strings.TrimSuffix(tok, "Shape")
	}
	return g, tok
}

// effect meshes (engine glow, lights, shadow planes, decals, pulses) draw as solid slabs in a hologram
// (ENGINEJET, AFTERBURN: a starship's exhaust jets, long cones behind the engines that drew as solid shapes bigger than
// the ship, owner 2026-11-24; VFX, PULSELINE: eject and pulse effects; GRAVITYVOLUME, COLLISION_MAT: the
// frigates' invisible gravity and collision boxes, which came in as big blocks over the deck)
var effectMaterialRe = regexp.MustCompile(`SHADOW|HOVER_ENGINE|RADIALPULSE|GLOW|LIGHT|DECAL|SCROLLINGBAR|FREIGHTERSHIELD|BLINKSCROLL|ENTRANCEMARKER|FLAME|BEAM|ENGINEJET|AFTERBURN|VFX|PULSELINE|GRAVITYVOLUME|COLLISION_MAT`)

func skipMaterial(m string) bool {
	if i := strings.LastIndexAny(m, `\/`); i >= 0 {
		m = m[i+1:]
	}
	// TRIMLIGHTS is a ship's own plating with light strips painted on, not a light: the Dreadnought's main body, bridge,
	// gun towers and turrets wear it (a player 2026-12-31: a whole band of the hull was missing in Blender)
	return effectMaterialRe.MatchString(strings.ReplaceAll(strings.ToUpper(m), "TRIMLIGHT", "TRIM"))
}

func skipReference(path string) bool {
	p := strings.ToUpper(strings.ReplaceAll(path, `\`, "/"))
	return strings.Contains(p, "INTERIOR") || strings.Contains(p, "FLAME") || strings.Contains(p, "SHIELD") ||
		strings.Contains(p, "/EFFECTS/") || strings.Contains(p, "/DECALS/") || strings.Contains(p, "/ANIMS/") || strings.Contains(p, `\ANIMS\`)
}

type partGroup struct {
	Group   string       `json:"group"`
	Options []partOption `json:"options"`
}
type partOption struct {
	ID     string      `json:"id"`
	Groups []partGroup `json:"groups,omitempty"`
}

// groupsUnder lists the choices found below a node: in its own children, inside referenced scenes,
// and nested inside each option.
func groupsUnder(n *sceneNode, depth int) []partGroup {
	if depth > 12 {
		return nil
	}
	var out []partGroup
	var order []string
	byGroup := map[string]map[string][]*sceneNode{}
	for _, k := range n.Kids {
		if g, _ := optionOf(k.Name); strings.HasPrefix(k.Name, "_") && g != "" {
			g, o := optionOf(k.Name)
			if byGroup[g] == nil {
				byGroup[g] = map[string][]*sceneNode{}
				order = append(order, g)
			}
			byGroup[g][o] = append(byGroup[g][o], k)
		} else {
			out = append(out, groupsUnder(k, depth+1)...)
		}
	}
	if n.Type == "REFERENCE" && !skipReference(n.Attrs["SCENEGRAPH"]) {
		if s, err := loadScene(n.Attrs["SCENEGRAPH"]); err == nil {
			out = append(out, groupsUnder(s, depth+1)...)
		}
	}
	for _, g := range order {
		pg := partGroup{Group: g}
		ids := make([]string, 0, len(byGroup[g]))
		for o := range byGroup[g] {
			ids = append(ids, o)
		}
		sort.Strings(ids)
		for _, o := range ids {
			opt := partOption{ID: o}
			for _, k := range byGroup[g][o] {
				opt.Groups = append(opt.Groups, groupsUnder(k, depth+1)...)
			}
			pg.Options = append(pg.Options, opt)
		}
		out = append(out, pg)
	}
	return out
}

// pickFor returns the chosen option of a group: the owner's pick, or a stable guess from the seed.
func pickFor(group string, opts []string, picks map[string]string, seed string) string {
	// a group name can repeat at different depths (the multi-tool's _MultiTool holds another _MultiTool), so a pick
	// may hold one choice per depth, joined with "|": the one that's an option here applies
	if p, ok := picks[group]; ok {
		for _, want := range strings.Split(p, "|") {
			for _, o := range opts {
				if o == want {
					return want
				}
			}
		}
	}
	h := fnv.New32a()
	h.Write([]byte(seed + "|" + group))
	return opts[int(h.Sum32()%uint32(len(opts)))]
}

// ------------------------------------------------------------------ building a mesh

type mat4 [16]float64

func matMul(a, b mat4) mat4 {
	var r mat4
	for i := 0; i < 4; i++ {
		for j := 0; j < 4; j++ {
			for k := 0; k < 4; k++ {
				r[i*4+j] += a[i*4+k] * b[k*4+j]
			}
		}
	}
	return r
}

func identity() mat4 { return mat4{1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1} }

func transformOf(t [9]float32) mat4 {
	rx, ry, rz := float64(t[0])*math.Pi/180, float64(t[1])*math.Pi/180, float64(t[2])*math.Pi/180
	cx, sx, cy, sy, cz, sz := math.Cos(rx), math.Sin(rx), math.Cos(ry), math.Sin(ry), math.Cos(rz), math.Sin(rz)
	// R = Ry * Rx * Rz (turned round Z first, then X, then Y), then scale. It was Rz * Ry * Rx, which is the same for
	// a part turned round one axis only but threw parts turned round two or three out of place (a player 2027-01-01:
	// the Dreadnought's girders and fins stuck out of its sides; the Nomad lost a part, the Minotaur an armour plate).
	// Checked on the player's skeleton: with this order the scene's joints land on the geometry's bind pose (0.5 mm,
	// 0.15 degrees on average, against 0.93 m and 137 degrees before).
	r := [9]float64{
		cy*cz + sy*sx*sz, -cy*sz + sy*sx*cz, sy * cx,
		cx * sz, cx * cz, -sx,
		-sy*cz + cy*sx*sz, sy*sz + cy*sx*cz, cy * cx,
	}
	s := [3]float64{float64(t[3]), float64(t[4]), float64(t[5])}
	for i, v := range s {
		if v == 0 {
			s[i] = 1
		}
	}
	return mat4{
		r[0] * s[0], r[1] * s[1], r[2] * s[2], float64(t[6]),
		r[3] * s[0], r[4] * s[1], r[5] * s[2], float64(t[7]),
		r[6] * s[0], r[7] * s[1], r[8] * s[2], float64(t[8]),
		0, 0, 0, 1,
	}
}

type meshOut struct {
	pos []float32
	idx []uint32
	// only: when set, just the geometry under the chosen option of this group (a part's thumbnail)
	only      string
	onlyDepth int // which of the same-named groups along the path (1 = the outermost)
	inside    int
	// collect: also keep each mesh as it was placed (the traveller export needs the skin data per mesh)
	collect bool
	parts   []meshPart
	// pieces: option groups that start a piece of their own (upper-case group -> label, the traveller's outfit
	// slots); each collected part is tagged with the outermost one it sits under
	pieces map[string]string
	piece  string
	// byRef: each referenced scene is a piece of its own, named after its node (a starship for Blender: cockpit,
	// wings, thrusters, landing gear… as separate objects, owner 2026-12-08: "I can't change or move any of the parts")
	byRef   bool
	inJoint bool                  // byRef: already inside a piece that starts at a joint
	pivots  map[string][3]float64 // byRef: where each piece turns (its joint, or where its part is placed)
	animate bool                  // byRef: pieces under an animated node get the game's landing clips (shipanims.go)
	actx    *animCtx              // the scene being walked has clips
	refName string                // byRef: the label of the part being walked ("Landing Gear Front")
	chose   []string              // tests: the option nodes walked
}

type meshPart struct {
	name, material string
	s              *meshStream
	geo            *geomStreams
	m              mat4 // model space
	skinned        bool
	firstSkin      int         // FIRSTSKINMAT: where this mesh's bone slots start in geo.skinLayout
	piece          string      // the outfit slot it belongs to (meshOut.pieces), "" when none
	pivot          *[3]float64 // byRef: the piece's pivot in model space (nil: its middle)
	anim           *partAnim   // animate: what the piece does in each clip
}

func (o *meshOut) add(s *meshStream, m mat4) {
	base := uint32(len(o.pos) / 3)
	for v := 0; v+2 < len(s.pos); v += 3 {
		x, y, z := float64(s.pos[v]), float64(s.pos[v+1]), float64(s.pos[v+2])
		o.pos = append(o.pos,
			float32(m[0]*x+m[1]*y+m[2]*z+m[3]),
			float32(m[4]*x+m[5]*y+m[6]*z+m[7]),
			float32(m[8]*x+m[9]*y+m[10]*z+m[11]))
	}
	nv := uint32(len(s.pos) / 3)
	flip := m.mirrors()
	for k := 0; k+2 < len(s.idx); k += 3 {
		a, b, c := s.idx[k], s.idx[k+1], s.idx[k+2]
		if a < nv && b < nv && c < nv {
			if flip {
				b, c = c, b
			}
			o.idx = append(o.idx, base+a, base+b, base+c)
		}
	}
}

// mirrors: the transform turns the model inside out (a negative scale, as the game uses for the mirrored half of a
// part: the pirate Dreadnought's deck sides, a player 2026-12-31), so its triangles must be wound the other way or
// they face inwards and vanish in Blender, which hides back faces
func (m mat4) mirrors() bool {
	return m[0]*(m[5]*m[10]-m[6]*m[9])-m[1]*(m[4]*m[10]-m[6]*m[8])+m[2]*(m[4]*m[9]-m[5]*m[8]) < 0
}

func (o *meshOut) setPivot(piece string, m mat4) {
	if o.pivots == nil {
		o.pivots = map[string][3]float64{}
	}
	if _, ok := o.pivots[piece]; !ok {
		o.pivots[piece] = [3]float64{m[3], m[7], m[11]}
	}
}

var (
	pieceSuffixRe = regexp.MustCompile(`x[A-Z]+$`)
	pieceCamelRe  = regexp.MustCompile(`([a-z])([A-Z])`)
)

// refPieceLabel: "_Wings_S13xNEVER" -> "Wings S13", "LandingGearFront" -> "Landing Gear Front"
func refPieceLabel(name string) string {
	n := pieceSuffixRe.ReplaceAllString(strings.Trim(name, "_"), "")
	n = pieceCamelRe.ReplaceAllString(n, "$1 $2")
	return strings.Join(strings.Fields(strings.ReplaceAll(n, "_", " ")), " ")
}

// ridesJoint: does a mesh under a joint hang on it (placed by the joints above it, like any other node) rather
// than sit where it was modelled (skinned, or rigidly bound, its vertices already in the model's space)? A mesh
// with a run of skin matrices is skinned. Otherwise its shape decides: a part modelled round its own pivot (the Iron
// Vulture's turbine discs, wingss13's "Rotate"/"Spin…mesh") has its vertices round its origin and only lands in
// place through the joints, while a part modelled in place (the haulers' landing gear, whose joint angles don't
// match the mesh) has them out where it belongs. Checked on the owner's hauler files (2026-12-08): both right.
func ridesJoint(n *sceneNode, s *meshStream) bool {
	rides, _ := jointFit(n, s)
	return rides
}

// jointFit: ridesJoint, and the part's size (its longest side)
func jointFit(n *sceneNode, s *meshStream) (bool, float64) {
	first, _ := strconv.Atoi(n.Attrs["FIRSTSKINMAT"])
	last, _ := strconv.Atoi(n.Attrs["LASTSKINMAT"])
	if last > first || len(s.pos) < 3 {
		return false, 0
	}
	lo := [3]float64{math.Inf(1), math.Inf(1), math.Inf(1)}
	hi := [3]float64{math.Inf(-1), math.Inf(-1), math.Inf(-1)}
	for v := 0; v+2 < len(s.pos); v += 3 {
		for c := 0; c < 3; c++ {
			lo[c] = math.Min(lo[c], float64(s.pos[v+c]))
			hi[c] = math.Max(hi[c], float64(s.pos[v+c]))
		}
	}
	size := math.Max(hi[0]-lo[0], math.Max(hi[1]-lo[1], hi[2]-lo[2]))
	off := math.Hypot(math.Hypot((lo[0]+hi[0])/2, (lo[1]+hi[1])/2), (lo[2]+hi[2])/2)
	return off <= math.Max(0.5, 0.2*size), size
}

// strayOnJoint: a small piece under a joint that neither hangs on it nor sits where it was modelled: it has a place
// of its own, but only through the joints, whose angles don't match the mesh (the haulers' gear: four 20 cm trim
// plates sharing one shape floated beside the ship, owner 2026-12-08). Left out rather than drawn in the wrong place.
func strayOnJoint(n *sceneNode, s *meshStream) bool {
	rides, size := jointFit(n, s)
	if rides || size == 0 || size > 0.5 {
		return false
	}
	return n.T != [9]float32{0, 0, 0, 1, 1, 1, 0, 0, 0}
}

func buildMesh(scenePath string, picks map[string]string, seed string, lod int, out *meshOut, parent mat4, depth int) error {
	if depth > 12 {
		return nil
	}
	root, err := loadScene(scenePath)
	if err != nil {
		return err
	}
	if out.animate {
		prevCtx := out.actx
		out.actx = nil
		if a := animsForScene(scenePath, root); a != nil {
			out.actx = &animCtx{a: a, parent: parent}
		}
		defer func() { out.actx = prevCtx }()
	}
	var lodNodes []string // scenes drawn at the LODNODE locator (see LOCATOR below)
	var lodAt mat4
	lodSeen := false
	var chain []*sceneNode // the nodes from this scene's root down to the one being walked
	var geo *geomStreams
	names := map[string]bool{} // picks["_names"]: option node names joined with "|" (a companion's Descriptors)
	for _, x := range strings.Split(picks["_names"], "|") {
		if x != "" {
			names[strings.ToUpper(x)] = true
		}
	}
	// a name can choose "nothing": a fighter's wings without a fin are FIGHT_WINGB = _WINGS_B, _ACC_NONE1, and the scene
	// has no _Acc_None1 node, only _Acc_A1 (the fin), so without this the guess always picked the fin (a player,
	// 2026-12-09: DryDock showed a fin his ship doesn't have)
	nameGroups := map[string]bool{} // groups named only by a "NONE" option
	for x := range names {
		if g, o := optionOf(x); g != "" && strings.HasPrefix(o, "NONE") {
			nameGroups[g] = true
		}
	}
	// Meshes under a JOINT are skinned: their vertices are already in the model's space (their
	// AABB attributes say so), so they take the transform from above the skeleton, not the joints'.
	// A mesh that only rides on a joint (a hauler's turning engine, owner 2026-12-08: the Iron Vulture's
	// right turbine sat under the hull) is not skinned: its vertices are the joint's own, so it takes the
	// joint's transform after all (`ridesJoint`).
	var walk func(n *sceneNode, m mat4, bind *mat4)
	walk = func(n *sceneNode, m mat4, bind *mat4) {
		chain = append(chain, n)
		defer func() { chain = chain[:len(chain)-1] }()
		if n.Type == "JOINT" && bind == nil {
			b := m
			bind = &b
		}
		m = matMul(m, transformOf(n.T))
		// a starship for Blender: the first joint that sits somewhere of its own starts a piece that turns there (the
		// Iron Vulture's wings, each with its turbine, on L_Wing_JNT / R_Wing_JNT; a landing gear leg on its root)
		if out.byRef && n.Type == "JOINT" && !out.inJoint && (n.T[6] != 0 || n.T[7] != 0 || n.T[8] != 0) {
			prevPiece := out.piece
			out.piece = strings.TrimSpace(out.piece + " " + refPieceLabel(strings.TrimSuffix(strings.TrimSuffix(n.Name, "_JNT"), "JNT")))
			out.inJoint = true
			out.setPivot(out.piece, m)
			defer func() { out.piece, out.inJoint = prevPiece, false }()
		}
		switch n.Type {
		case "MODEL":
			if g := n.Attrs["GEOMETRY"]; g != "" && geo == nil {
				geo, _ = loadGeometry(g)
			}
		case "COLLISION", "LIGHT":
			return
		case "LOCATOR":
			// a frigate's close-up parts (repair vents, cargo bays, the engine reactor) aren't in its LOD scenes: the
			// type's data entity names <type>LODNODE.SCENE.MBIN, drawn at the LOCATOR called LODNODE (a player
			// 2027-01-01: the combat, pirate, industrial and support frigates had a hole where the vent goes)
			if a := n.Attrs["ATTACHMENT"]; a != "" {
				lodNodes = append(lodNodes, entityLodNodes(a)...)
			}
			if strings.EqualFold(n.Name, "LODNODE") {
				lodAt, lodSeen = m, true
			}
		case "MESH":
			if geo != nil {
				s := geo.byName[strings.ToUpper(n.Name)]
				if s == nil {
					s = geo.byHash[n.Attrs["HASH"]]
				}
				if s != nil && !skipMaterial(n.Attrs["MATERIAL"]) && (out.only == "" || out.inside >= out.onlyDepth) {
					if bind != nil && strayOnJoint(n, s) {
						break
					}
					if bind != nil && ridesJoint(n, s) {
						bind = nil
					}
					if bind != nil {
						out.add(s, *bind)
					} else {
						out.add(s, m)
					}
					if out.collect {
						p := meshPart{name: n.Name, material: n.Attrs["MATERIAL"], s: s, geo: geo, m: m, skinned: bind != nil, piece: out.piece}
						if pv, ok := out.pivots[out.piece]; ok {
							p.pivot = &pv
						}
						if bind != nil {
							p.m = *bind
						}
						if out.actx != nil {
							if pa, rest, ok := out.actx.animFor(chain); ok {
								if l := refPieceLabel(pa.node); l != "" {
									base := out.refName
									if base == "" {
										base = p.piece
									}
									if !strings.HasSuffix(base, l) {
										base = strings.TrimSpace(base + " " + l)
									}
									p.piece = base
								}
								pv := [3]float64{rest[3], rest[7], rest[11]}
								p.pivot, p.anim = &pv, pa
							}
						}
						p.firstSkin, _ = strconv.Atoi(n.Attrs["FIRSTSKINMAT"])
						// the player character's meshes sit beside its skeleton, not under it, but carry bone data:
						// a mesh with a run of skin matrices (FIRSTSKINMAT..LASTSKINMAT) is skinned too
						if last, _ := strconv.Atoi(n.Attrs["LASTSKINMAT"]); last > p.firstSkin && len(s.bones) > 0 {
							p.skinned = true
						}
						out.parts = append(out.parts, p)
					}
				}
			}
		case "REFERENCE":
			if ref := n.Attrs["SCENEGRAPH"]; ref != "" && !skipReference(ref) {
				prev, prevJ, prevR := out.piece, out.inJoint, out.refName
				if out.byRef {
					if l := refPieceLabel(n.Name); l != "" {
						out.piece, out.refName = l, l
						out.inJoint = false
						if n.T[6] != 0 || n.T[7] != 0 || n.T[8] != 0 {
							out.setPivot(l, m) // placed somewhere of its own: it turns there
						}
					}
				}
				_ = buildMesh(ref, picks, seed, lod, out, m, depth+1)
				out.piece, out.inJoint, out.refName = prev, prevJ, prevR
			}
		}
		// pick one option per group, and one level of detail per mesh family
		opts := map[string][]string{}
		for _, k := range n.Kids {
			if g, _ := optionOf(k.Name); strings.HasPrefix(k.Name, "_") && g != "" {
				g, o := optionOf(k.Name)
				found := false
				for _, x := range opts[g] {
					found = found || x == o
				}
				if !found {
					opts[g] = append(opts[g], o)
				}
			}
		}
		chosen := map[string]string{}
		for g, o := range opts {
			sort.Strings(o)
			chosen[g] = pickFor(g, o, picks, seed)
		}
		// a creature's Descriptors name the exact option nodes it has (_TAIL_1, _TAIL_2… at each depth), in capitals
		if len(names) > 0 {
			for g := range opts {
				if nameGroups[strings.ToUpper(g)] {
					chosen[g] = "\x00none" // named, but by an option with no node: nothing is drawn unless a node matches below
				}
			}
			for _, k := range n.Kids {
				if g, o := optionOf(k.Name); strings.HasPrefix(k.Name, "_") && g != "" && names[strings.ToUpper(k.Name)] {
					chosen[g] = o
				}
			}
		}
		maxLod := map[string]int{}
		for _, k := range n.Kids {
			if k.Type == "MESH" {
				if mm := lodRe.FindStringSubmatch(k.Name); mm != nil {
					fam := lodRe.ReplaceAllString(k.Name, "")
					if d := int(mm[1][0] - '0'); d > maxLod[fam] {
						maxLod[fam] = d
					}
				}
			}
		}
		for _, k := range n.Kids {
			if g, o := optionOf(k.Name); strings.HasPrefix(k.Name, "_") && g != "" && chosen[g] != o {
				continue
			}
			if k.Type == "MESH" {
				if mm := lodRe.FindStringSubmatch(k.Name); mm != nil {
					want := lod
					if ml := maxLod[lodRe.ReplaceAllString(k.Name, "")]; want > ml {
						want = ml
					}
					if int(mm[1][0]-'0') != want {
						continue
					}
				}
			}
			if g, _ := optionOf(k.Name); strings.HasPrefix(k.Name, "_") && g != "" && testing.Testing() {
				out.chose = append(out.chose, k.Name)
			}
			in := out.only != "" && strings.HasPrefix(k.Name, "_") && strings.EqualFold(optionGroup(k.Name), out.only)
			if in {
				out.inside++
			}
			starts := ""
			if out.pieces != nil && out.piece == "" && strings.HasPrefix(k.Name, "_") {
				starts = out.pieces[strings.ToUpper(strings.TrimLeft(optionGroup(k.Name), "_"))]
				out.piece = starts
			}
			walk(k, m, bind)
			if starts != "" {
				out.piece = ""
			}
			if in {
				out.inside--
			}
		}
	}
	walk(root, parent, nil)
	if lodSeen && depth < 12 {
		for _, ref := range lodNodes {
			_ = buildMesh(ref, picks, seed, lod, out, lodAt, depth+1)
		}
	}
	return nil
}

var entityLodRe = regexp.MustCompile(`(?i)MODELS[/\\][A-Z0-9_/\\]*LODNODE\.SCENE\.MBIN`)

// entityLodNodes: the LODNODE scenes an entity file names (a frigate type's data entity)
func entityLodNodes(entity string) []string {
	if !strings.HasSuffix(strings.ToUpper(entity), "DATA.ENTITY.MBIN") {
		return nil
	}
	b, err := gameFile(entity)
	if err != nil {
		return nil
	}
	var out []string
	for _, m := range entityLodRe.FindAll(b, -1) {
		out = append(out, string(m))
	}
	return out
}

// ------------------------------------------------------------------ handlers

var scenePathRe = regexp.MustCompile(`^models/[a-z0-9_/\-.]+\.scene\.mbin$`)

func sceneParam(r *http.Request) (string, error) {
	p := normGamePath(r.URL.Query().Get("scene"))
	if !scenePathRe.MatchString(p) || strings.Contains(p, "..") {
		return "", errors.New("not a model path")
	}
	return p, nil
}

// GET /api/model/parts?scene=… : the choices a model offers, as a tree.
func handleModelParts(w http.ResponseWriter, r *http.Request) {
	p, err := sceneParam(r)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	root, err := loadScene(p)
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	groups := groupsUnder(root, 0)
	if groups == nil {
		groups = []partGroup{}
	}
	writeJSON(w, map[string]any{"scene": p, "groups": groups})
}

// GET /api/model/mesh?scene=…&seed=…&lod=…&picks={json} : the model as one triangle mesh.
// Binary: "HSEM", u32 vertex count, u32 index count, float32 xyz per vertex, uint32 indices.
func handleModelMesh(w http.ResponseWriter, r *http.Request) {
	p, err := sceneParam(r)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	picks := map[string]string{}
	if s := r.URL.Query().Get("picks"); s != "" {
		_ = json.Unmarshal([]byte(s), &picks)
	}
	resolvePickGroups(picks)
	lod, _ := strconv.Atoi(r.URL.Query().Get("lod"))
	out := &meshOut{only: r.URL.Query().Get("only"), onlyDepth: 1}
	if d, err := strconv.Atoi(r.URL.Query().Get("depth")); err == nil && d > 1 {
		out.onlyDepth = d
	}
	if err := buildMesh(p, picks, r.URL.Query().Get("seed"), lod, out, identity(), 0); err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	if len(out.idx) == 0 {
		if lz := lodZeroScene(p); lz != "" {
			out = &meshOut{only: out.only, onlyDepth: out.onlyDepth}
			_ = buildMesh(lz, picks, r.URL.Query().Get("seed"), lod, out, identity(), 0)
		}
	}
	if len(out.idx) == 0 {
		http.Error(w, "the model has no geometry", http.StatusNotFound)
		return
	}
	buf := make([]byte, 12+4*len(out.pos)+4*len(out.idx))
	copy(buf, "HSEM")
	binary.LittleEndian.PutUint32(buf[4:], uint32(len(out.pos)/3))
	binary.LittleEndian.PutUint32(buf[8:], uint32(len(out.idx)))
	o := 12
	for _, f := range out.pos {
		binary.LittleEndian.PutUint32(buf[o:], math.Float32bits(f))
		o += 4
	}
	for _, i := range out.idx {
		binary.LittleEndian.PutUint32(buf[o:], i)
		o += 4
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("Cache-Control", "private, max-age=3600")
	w.Write(buf)
}
