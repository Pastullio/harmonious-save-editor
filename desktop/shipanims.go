package main

// Ship animations in Blender (owner 2026-12-29, "LiveLink: ship animations in Blender"). A starship part's landing
// gear (and the like) has the game's own clips beside its scene: <dir>/anims/<x>_land / _takeoff (dropships, pods,
// shuttles, the royal and squid gear), <x>_landinggear_deploy / _retract (cockpits). animsForScene finds the clips
// whose nodes are the scene's, and buildMesh (meshOut.animate, set for a starship for Blender) gives every mesh under
// an animated node a piece of its own that turns at that node, with what the node does in each clip.
//
// The clips carry each node's turn (quaternion) and place; a node they don't name keeps the scene's transform. The
// scene's own JOINT angles don't agree with the clips (the gear's are at a gimbal lock and read another way, see
// models.go), so "rest" is the clips' own: the still clip <x>.anim.mbin when there is one, else the take-off clip's
// first frame (on the ground), else the landing clip's last. A piece moves by W(frame) · W(rest)⁻¹, so it sits where
// the static model has it at rest whatever the scene's angles say.

import (
	"math"
	"path"
	"regexp"
	"sort"
	"strings"
	"sync"
)

type shipClip struct {
	name   string // what Blender calls the action: "Gear down", "Gear up", "Landing"…
	clip   *animClip
	byNode map[string]*animTrack
}

type sceneAnims struct {
	clips []shipClip
	rest  map[string]*animTrack // node -> its rest turn and place (frame `restFrame` of restClip)
	restF int
	nodes map[string]bool // every node some clip animates
}

var (
	sceneAnimMu    sync.Mutex
	sceneAnimCache = map[string]*sceneAnims{}
	clipKindRe     = regexp.MustCompile(`(?i)(takeoff|retract|landing|land|deploy)$`)
)

func clipLabel(kind string) string {
	switch strings.ToLower(kind) {
	case "land", "deploy":
		return "Gear down"
	case "takeoff", "retract":
		return "Gear up"
	case "landing":
		return "Landing"
	}
	return kind
}

func trackMap(c *animClip) map[string]*animTrack {
	m := map[string]*animTrack{}
	for i := range c.Nodes {
		m[c.Nodes[i].N] = &c.Nodes[i]
	}
	return m
}

// animsForScene: the scene's landing clips, or nil
func animsForScene(scenePath string, root *sceneNode) *sceneAnims {
	scenePath = normGamePath(scenePath)
	sceneAnimMu.Lock()
	if a, ok := sceneAnimCache[scenePath]; ok {
		sceneAnimMu.Unlock()
		return a
	}
	sceneAnimMu.Unlock()
	var out *sceneAnims
	defer func() {
		sceneAnimMu.Lock()
		sceneAnimCache[scenePath] = out
		sceneAnimMu.Unlock()
	}()
	names := map[string]bool{}
	var walk func(n *sceneNode)
	walk = func(n *sceneNode) {
		names[n.Name] = true
		for _, k := range n.Kids {
			walk(k)
		}
	}
	walk(root)
	dir := path.Dir(scenePath)
	stem := strings.TrimSuffix(path.Base(scenePath), ".scene.mbin")
	var still *animClip
	found := map[string]shipClip{}
	for _, f := range allGameFiles() {
		n := normGamePath(f)
		if !strings.HasSuffix(n, ".anim.mbin") || !(path.Dir(n) == dir || path.Dir(n) == dir+"/anims") {
			continue
		}
		base := strings.TrimSuffix(path.Base(n), ".anim.mbin")
		raw, err := gameFile(n)
		if err != nil {
			continue
		}
		c, err := parseAnimClip(raw)
		if err != nil || c.Frames < 2 && base != stem {
			continue
		}
		// a clip belongs to this scene when most of the nodes it names are the scene's
		hit := 0
		for _, t := range c.Nodes {
			if names[t.N] {
				hit++
			}
		}
		if hit == 0 || hit*2 < len(c.Nodes) {
			continue
		}
		if base == stem {
			still = c
			continue
		}
		m := clipKindRe.FindStringSubmatch(strings.ReplaceAll(base, "_", ""))
		if m == nil || c.Frames < 2 {
			continue
		}
		label := clipLabel(m[1])
		if _, dup := found[label]; dup {
			continue
		}
		found[label] = shipClip{name: label, clip: c, byNode: trackMap(c)}
	}
	if len(found) == 0 {
		return nil
	}
	a := &sceneAnims{nodes: map[string]bool{}}
	for _, k := range []string{"Gear down", "Gear up", "Landing"} {
		if c, ok := found[k]; ok {
			a.clips = append(a.clips, c)
			for n := range c.byNode {
				if names[n] {
					a.nodes[n] = true
				}
			}
		}
	}
	switch {
	case still != nil:
		a.rest, a.restF = trackMap(still), 0
	case found["Gear up"].clip != nil:
		a.rest, a.restF = found["Gear up"].byNode, 0
	case found["Gear down"].clip != nil:
		a.rest, a.restF = found["Gear down"].byNode, found["Gear down"].clip.Frames-1
	default:
		a.rest, a.restF = found["Landing"].byNode, found["Landing"].clip.Frames-1
	}
	out = a
	return out
}

// the track's turn and place at frame f (a still track has one of each)
func trackAt(t *animTrack, f int) mat4 {
	r := t.R
	if len(r) > 4 {
		if f*4+4 > len(r) {
			f = len(r)/4 - 1
		}
		r = r[f*4 : f*4+4]
	}
	p := t.T
	if len(p) > 3 {
		g := f
		if g*3+3 > len(p) {
			g = len(p)/3 - 1
		}
		p = p[g*3 : g*3+3]
	}
	x, y, z, w := float64(r[0]), float64(r[1]), float64(r[2]), float64(r[3])
	if l := math.Sqrt(x*x + y*y + z*z + w*w); l > 0 {
		x, y, z, w = x/l, y/l, z/l, w/l
	}
	return mat4{
		1 - 2*(y*y+z*z), 2 * (x*y - z*w), 2 * (x*z + y*w), float64(p[0]),
		2 * (x*y + z*w), 1 - 2*(x*x+z*z), 2 * (y*z - x*w), float64(p[1]),
		2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2*(x*x+y*y), float64(p[2]),
		0, 0, 0, 1,
	}
}

// animCtx: the scene being walked, its clips and where its root sits in the model
type animCtx struct {
	a      *sceneAnims
	parent mat4
	cache  map[string]animDone
}

type animDone struct {
	pa   *partAnim
	rest mat4
}

// partAnim: what one piece does in each clip, as the model-space change from rest per frame
type partAnim struct {
	node   string
	clips  []string
	deltas [][]mat4
}

// chainWorld: the model-space matrix of the last node of chain, each node taking its track from pick (nil: the scene's)
func chainWorld(parent mat4, chain []*sceneNode, pick func(n string) *mat4) mat4 {
	m := parent
	for _, n := range chain {
		if l := pick(n.Name); l != nil {
			m = matMul(m, *l)
		} else {
			m = matMul(m, transformOf(n.T))
		}
	}
	return m
}

// animFor: the deepest node of chain a clip moves, its rest matrix and what it does in every clip
func (c *animCtx) animFor(chain []*sceneNode) (*partAnim, mat4, bool) {
	k := -1
	for i, n := range chain {
		if c.a.nodes[n.Name] {
			k = i
		}
	}
	if k < 0 {
		return nil, mat4{}, false
	}
	if d, ok := c.cache[chain[k].Name]; ok {
		return d.pa, d.rest, true
	}
	ch := chain[:k+1]
	// a mesh (or locator) the clip names is moved in the scene root's space, past its parents: the gear's meshes are
	// modelled in place, and their tracks start at no turn and no move (the front gear's LandingGear_F sits under
	// LGEnd_F with a transform of its own in the scene, yet its take-off track starts at zero)
	if chain[k].Type != "JOINT" {
		ch = []*sceneNode{chain[k]}
	}
	rest := chainWorld(c.parent, ch, func(n string) *mat4 {
		if t := c.a.rest[n]; t != nil {
			m := trackAt(t, c.a.restF)
			return &m
		}
		return nil
	})
	inv := invert(rest)
	pa := &partAnim{node: chain[k].Name}
	for _, sc := range c.a.clips {
		ds := make([]mat4, sc.clip.Frames)
		for f := range ds {
			w := chainWorld(c.parent, ch, func(n string) *mat4 {
				if t := sc.byNode[n]; t != nil {
					m := trackAt(t, f)
					return &m
				}
				if t := c.a.rest[n]; t != nil {
					m := trackAt(t, c.a.restF)
					return &m
				}
				return nil
			})
			ds[f] = matMul(w, inv)
		}
		pa.clips = append(pa.clips, sc.name)
		pa.deltas = append(pa.deltas, ds)
	}
	if c.cache == nil {
		c.cache = map[string]animDone{}
	}
	c.cache[chain[k].Name] = animDone{pa, rest}
	return pa, rest, true
}

// quatOf: the rotation of a rigid row-major matrix as x, y, z, w
func quatOf(m mat4) [4]float64 {
	a, b, c := m[0], m[5], m[10]
	var x, y, z, w float64
	if tr := a + b + c; tr > 0 {
		s := math.Sqrt(tr+1) * 2
		w, x, y, z = s/4, (m[9]-m[6])/s, (m[2]-m[8])/s, (m[4]-m[1])/s
	} else if a > b && a > c {
		s := math.Sqrt(1+a-b-c) * 2
		w, x, y, z = (m[9]-m[6])/s, s/4, (m[1]+m[4])/s, (m[2]+m[8])/s
	} else if b > c {
		s := math.Sqrt(1+b-a-c) * 2
		w, x, y, z = (m[2]-m[8])/s, (m[1]+m[4])/s, s/4, (m[6]+m[9])/s
	} else {
		s := math.Sqrt(1+c-a-b) * 2
		w, x, y, z = (m[4]-m[1])/s, (m[2]+m[8])/s, (m[6]+m[9])/s, s/4
	}
	l := math.Sqrt(x*x + y*y + z*z + w*w)
	return [4]float64{x / l, y / l, z / l, w / l}
}

// clipNames: the clips the pieces have, in a steady order
func clipNames(parts []meshPart) []string {
	seen := map[string]bool{}
	var out []string
	for _, p := range parts {
		if p.anim != nil {
			for _, c := range p.anim.clips {
				if !seen[c] {
					seen[c] = true
					out = append(out, c)
				}
			}
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return shipClipRank(out[i]) < shipClipRank(out[j]) })
	return out
}

func shipClipRank(n string) int {
	switch n {
	case "Gear down":
		return 0
	case "Gear up":
		return 1
	}
	return 2
}
