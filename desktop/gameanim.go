package main

// Reading the traveller's own animations out of the game (owner, 2026-12-17), for Animate in the Blender add-on. Read
// from the player's install each time, never stored with DryDock.
//
// TkAnimMetadata (libMBIN, checked on the owner's 632 player files): 0x20 the still frame, 0x50 the list of frames
// (0x30 each; a frame is three lists: rotations, scales, translations), 0x60 the nodes (0x20 each: name, then rotation,
// scale and translation index), 0x70 frame and node counts, 0x78 whether it runs at 30 frames a second (else 60). An
// index below the length of a frame's list is animated; the rest count on into the still frame's list. The values are
// the joint's own place and turn against its parent, on the same skeleton as the model (travellerJoints).

import (
	"encoding/binary"
	"fmt"
	"math"
	"net/http"
	"regexp"
	"strings"
)

const animGUID = 0xA2744D2D181CDEC5

const travellerAnims = "models/common/player/playercharacter/anims/"

type animJoint struct {
	R [][4]float64 `json:"r"` // x y z w; one entry when it never changes
	T [][3]float64 `json:"t"`
}

type animClip struct {
	FPS    int                   `json:"fps"`
	Frames int                   `json:"frames"`
	Joints map[string]*animJoint `json:"joints"`
}

func round5(v float64) float64 { return math.Round(v*1e5) / 1e5 }

// animQuat unpacks a rotation: three 15-bit numbers, the largest of the four left out; which one is in the top bits.
func animQuat(b []byte) [4]float64 {
	x, y, z := binary.LittleEndian.Uint16(b), binary.LittleEndian.Uint16(b[2:]), binary.LittleEndian.Uint16(b[4:])
	drop := 3 - int((y>>15)|((x>>14)&2))
	const s = 1 / (0x3FFF * math.Sqrt2)
	v := [3]float64{s * (float64(x&0x7FFF) - 0x3FFF), s * (float64(y&0x7FFF) - 0x3FFF), s * (float64(z&0x7FFF) - 0x3FFF)}
	w := math.Sqrt(math.Max(0, 1-v[0]*v[0]-v[1]*v[1]-v[2]*v[2]))
	var q [4]float64
	for i, j := 0, 0; i < 4; i++ {
		if i == drop {
			q[i] = round5(w)
		} else {
			q[i] = round5(v[j])
			j++
		}
	}
	return q
}

// animJointName: "player01_l_leg_HipSHJnt" is the model's "l_leg_Hip".
func animJointName(n string) string {
	return strings.TrimSuffix(strings.TrimPrefix(n, "player01_"), "SHJnt")
}

func parseAnim(raw []byte, what string) (*animClip, error) {
	m, err := openMbin(raw, animGUID, what)
	if err != nil {
		return nil, err
	}
	fa, fn := m.list(0x50)
	na, nn := m.list(0x60)
	if fn < 1 || fn > 20000 || nn < 1 || nn > 5000 || !m.ok(fa, fn*0x30) || !m.ok(na, nn*0x20) {
		return nil, fmt.Errorf("%s has no frames", what)
	}
	// each list of each frame, worked out once
	type lists struct{ ra, rn, ta, tn int }
	read := func(p int) (l lists) {
		l.ra, l.rn = m.list(p)
		l.rn /= 3
		l.ta, l.tn = m.list(p + 0x20)
		return
	}
	still, frames := read(0x20), make([]lists, fn)
	for i := range frames {
		frames[i] = read(fa + i*0x30)
		if frames[i].rn != frames[0].rn || frames[i].tn != frames[0].tn {
			return nil, fmt.Errorf("%s has frames that don't match", what)
		}
	}
	c := &animClip{FPS: 60, Frames: fn, Joints: map[string]*animJoint{}}
	if m.u8(0x78) == 1 {
		c.FPS = 30
	}
	rot := func(l lists, i int) ([4]float64, bool) {
		if i < 0 || i >= l.rn || !m.ok(l.ra+i*6, 6) {
			return [4]float64{}, false
		}
		return animQuat(m.d[l.ra+i*6:]), true
	}
	trans := func(l lists, i int) ([3]float64, bool) {
		p := l.ta + i*16
		if i < 0 || i >= l.tn || !m.ok(p, 12) {
			return [3]float64{}, false
		}
		v := [3]float64{round5(float64(m.f32(p))), round5(float64(m.f32(p + 4))), round5(float64(m.f32(p + 8)))}
		for _, x := range v {
			if math.IsNaN(x) || math.Abs(x) > 1000 {
				return v, false
			}
		}
		return v, true
	}
	for i := 0; i < nn; i++ {
		p := na + i*0x20
		name := animJointName(m.vstr(p))
		if name == "" {
			continue
		}
		j, ok := &animJoint{}, true
		if ri := int(m.i32(p + 0x10)); ri < frames[0].rn {
			for _, f := range frames {
				q, good := rot(f, ri)
				ok = ok && good
				j.R = append(j.R, q)
			}
		} else {
			q, good := rot(still, ri-frames[0].rn)
			ok = ok && good
			j.R = append(j.R, q)
		}
		if ti := int(m.i32(p + 0x18)); ti < frames[0].tn {
			for _, f := range frames {
				v, good := trans(f, ti)
				ok = ok && good
				j.T = append(j.T, v)
			}
		} else {
			v, good := trans(still, ti-frames[0].tn)
			ok = ok && good
			j.T = append(j.T, v)
		}
		if !ok {
			return nil, fmt.Errorf("%s: the numbers of joint %s can't be read", what, name)
		}
		c.Joints[name] = j
	}
	return c, nil
}

var animNameRe = regexp.MustCompile(`^[a-z0-9_]+(/[a-z0-9_]+)*$`)

// GET /api/live/anims?names=emotes/0h_emote_laugh,idles/… -> {clips: {name: clip}, missing: [names]}. Names are files
// under the traveller's anims folder, without .anim.mbin.
func handleLiveAnims(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "GET only", http.StatusMethodNotAllowed)
		return
	}
	if _, err := openGamePaks(); err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	names := strings.Split(r.URL.Query().Get("names"), ",")
	if len(names) > 60 {
		http.Error(w, "too many at once", http.StatusBadRequest)
		return
	}
	clips, missing := map[string]*animClip{}, []string{}
	for _, n := range names {
		if !animNameRe.MatchString(n) {
			http.Error(w, "not an animation's name", http.StatusBadRequest)
			return
		}
		raw, err := gameFile(travellerAnims + n + ".anim.mbin")
		if err == nil {
			var c *animClip
			if c, err = parseAnim(raw, n+".anim.mbin"); err == nil {
				clips[n] = c
				continue
			}
		}
		missing = append(missing, n)
	}
	writeJSON(w, map[string]any{"clips": clips, "missing": missing})
}
