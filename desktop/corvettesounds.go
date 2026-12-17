package main

// Which corvette parts make sounds in the game (owner 2026-12-17: "show which parts make sounds in-game … in the
// SHIPWRIGHT Build Check window"; worked out from his three "Corvette files for the developer" zips).
//
// A part's sounds sit in the .entity.mbin files its scene attaches. An entity starts with a list of components
// (at 0x30: offset relative to 0x30, then the count; each entry 0x20: offset relative to the entry, then the
// component's type hash). The audio component (type 0x1CF33F48) names its sound at 0x3C of its data: a named one
// is a sound the part plays all the time (STA_22's "POI_Crystals", the server stack's "Base_Server", the tech
// walls' "Pl_Ship_Buildable_Prop_Radar"); an unnamed one carries sounds an animation or action plays (doors,
// airlock ramps, landing gear). The whole number at 0x30 of the data is how far away the sound is heard, in metres
// (most parts 90, the beacon 30, the drones 10, the fireplace 100, the space station's crystal, cube and gyroscope
// 10,000: heard all over a corvette, owner 2026-12-17: "nowhere near as intrusive or loud as the space station
// parts"); the volume itself is in the game's sound banks, which aren't read. Looping events played by actions (`…_Lp`, `…_Loop`, in mixed case: ALL-CAPS ones are animations) count as all the time.
//
// The scene the building table names is often only a placement scene: a station decoration's model is the scene
// beside it without "_placement", and the corvette's inside walls, airlocks and landing gear are picked by the
// game while building, so their prop scenes are matched by name (`corvettePropScenes`).

import (
	"encoding/binary"
	"encoding/json"
	"net/http"
	"regexp"
	"sort"
	"strings"
	"sync"
)

const audioComponentHash = 0x1CF33F48

// sound events are Mixed_Case ("Settlement_MediBay_Lp"); ALL-CAPS "…_LP"/"…_LOOP" names are animations
var loopNameRe = regexp.MustCompile(`\b[A-Z][A-Za-z0-9]*_[A-Za-z0-9_]*[a-z][A-Za-z0-9_]*_(?:Lp|Loop)\b`)

// entitySounds: the sound names an entity file plays all the time, and whether it has an audio component at all
func entitySounds(b []byte) (named []string, audio bool) {
	named, audio, _ = entitySoundsReach(b)
	return
}

// audioComponents calls fn with the data offset of each audio component in an entity file
func audioComponents(b []byte, fn func(d int)) {
	if len(b) < 0x40 {
		return
	}
	rel := binary.LittleEndian.Uint64(b[0x30:])
	n := int(binary.LittleEndian.Uint32(b[0x38:]))
	base := 0x30 + int(rel)
	if rel >= uint64(len(b)) || n <= 0 || n >= 512 || base+0x20*n > len(b) {
		return
	}
	for i := 0; i < n; i++ {
		e := base + 0x20*i
		if binary.LittleEndian.Uint32(b[e+8:]) != audioComponentHash {
			continue
		}
		d := e + int(binary.LittleEndian.Uint64(b[e:]))
		if d < e || d+0xBC > len(b) {
			continue
		}
		fn(d)
	}
}

// entitySoundsReach also gives the farthest hearing distance of its named sounds (0: not known)
func entitySoundsReach(b []byte) (named []string, audio bool, reach int) {
	seen := map[string]bool{}
	add := func(s string) {
		if s != "" && !seen[s] {
			seen[s] = true
			named = append(named, s)
		}
	}
	audioComponents(b, func(d int) {
		audio = true
		v := b[d+0x3C : d+0xBC]
		if z := strings.IndexByte(string(v), 0); z >= 0 {
			v = v[:z]
		}
		if plainName(string(v)) {
			add(string(v))
			if r := int(int32(binary.LittleEndian.Uint32(b[d+0x30:]))); r > reach && r < 1000000 {
				reach = r
			}
		}
	})
	for _, m := range loopNameRe.FindAll(b, -1) {
		add(string(m))
	}
	return named, audio, reach
}

func plainName(s string) bool {
	if len(s) < 3 {
		return false
	}
	for _, r := range s {
		if !(r == '_' || r >= '0' && r <= '9' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z') {
			return false
		}
	}
	return true
}

// partEntityFiles: the entity files a scene attaches, through the scenes it pulls in (three levels down), and through
// the model scene beside a placement scene
func partEntityFiles(sc string) []string {
	set, seen := map[string]bool{}, map[string]bool{}
	var walk func(string, int)
	walk = func(sc string, depth int) {
		if seen[sc] || depth > 3 {
			return
		}
		seen[sc] = true
		b, err := gameFile(sc)
		if err != nil {
			return
		}
		for _, m := range entityRefRe.FindAll(b, -1) {
			set[normGamePath(string(m))] = true
		}
		for _, m := range sceneRefRe.FindAll(b, -1) {
			walk(normGamePath(string(m)), depth+1)
		}
	}
	sc = normGamePath(sc)
	walk(sc, 0)
	if strings.HasSuffix(sc, "_placement.scene.mbin") {
		walk(strings.TrimSuffix(sc, "_placement.scene.mbin")+".scene.mbin", 0)
	}
	out := make([]string, 0, len(set))
	for e := range set {
		out = append(out, e)
	}
	sort.Strings(out)
	return out
}

const biggsParts = "models/common/spacecraft/biggs/modules/parts/"

var (
	wallPartRe = regexp.MustCompile(`^B_WALL_([A-Z]+?)(\d+)$`)
	alkPartRe  = regexp.MustCompile(`^B_ALK_(?:Z_)?([A-D])$`)
	lndPartRe  = regexp.MustCompile(`^B_LND_([A-D])$`)
	wallWords  = map[string]string{"KITC": "kitchen", "TECH": "tech", "PLAN": "planter", "MED": "med", "BUNK": "bunk", "TOIL": "toilet", "CARG": "cargo"}
)

// corvettePropScenes: the prop scenes the game picks for a corvette part while building (one per shape of an inside
// wall), matched by name, as the part's placement scene doesn't name them
func corvettePropScenes(id string, files []string) []string {
	id = strings.ToUpper(strings.TrimPrefix(id, "^"))
	var re *regexp.Regexp
	if m := wallPartRe.FindStringSubmatch(id); m != nil && wallWords[m[1]] != "" {
		re = regexp.MustCompile(`^` + regexp.QuoteMeta(biggsParts) + `wall_(?:ew|ns)_[a-z]_` + wallWords[m[1]] + m[2] + `\.scene\.mbin$`)
	} else if m := alkPartRe.FindStringSubmatch(id); m != nil {
		re = regexp.MustCompile(`^` + regexp.QuoteMeta(biggsParts) + `airlock_nesw_` + strings.ToLower(m[1]) + `\.scene\.mbin$`)
	} else if m := lndPartRe.FindStringSubmatch(id); m != nil {
		re = regexp.MustCompile(`^` + regexp.QuoteMeta(biggsParts) + `landinggear_leg_` + strings.ToLower(m[1]) + `\.scene\.mbin$`)
	} else {
		return nil
	}
	var out []string
	for _, f := range files {
		if re.MatchString(f) {
			out = append(out, f)
		}
	}
	return out
}

type partSound struct {
	Kind   string   `json:"kind"`             // "always": plays all the time; "used": when it moves, opens or is used
	Sounds []string `json:"sounds,omitempty"` // the game's names for the sounds it plays all the time
	Some   bool     `json:"some,omitempty"`   // only some of the shapes the game picks for it make the sound
	Reach  int      `json:"reach,omitempty"`  // how far away its all-the-time sound is heard, in metres (0: not known)
}

var partSounds = struct {
	sync.Mutex
	at    string
	m     map[string]*partSound // part ID (upper case, no ^) -> sound, nil: none
	files []string
}{}

func soundOfScenes(scenes []string) (*partSound, bool) {
	var named []string
	audio, with, reach := false, 0, 0
	seen := map[string]bool{}
	for _, sc := range scenes {
		has := false
		for _, e := range partEntityFiles(sc) {
			b, err := gameFile(e)
			if err != nil {
				continue
			}
			n, a, r := entitySoundsReach(b)
			if r > reach {
				reach = r
			}
			if a || len(n) > 0 {
				has = true
			}
			audio = audio || a
			for _, s := range n {
				if !seen[s] {
					seen[s] = true
					named = append(named, s)
				}
			}
		}
		if has {
			with++
		}
	}
	if len(named) == 0 && !audio {
		return nil, false
	}
	ps := &partSound{Kind: "used", Sounds: named}
	if len(named) > 0 {
		ps.Kind, ps.Reach = "always", reach
	}
	return ps, with < len(scenes)
}

// corvettePartSounds: the sound of each part ID asked for (parts without one are left out)
func corvettePartSounds(ids []string) map[string]*partSound {
	scenes, err := partScenes()
	if err != nil {
		return nil
	}
	partSounds.Lock()
	defer partSounds.Unlock()
	if partSounds.m == nil || partSounds.at != partTable.at {
		partSounds.m, partSounds.at, partSounds.files = map[string]*partSound{}, partTable.at, nil
	}
	upper := map[string]string{}
	for k, v := range scenes {
		upper[strings.ToUpper(strings.TrimPrefix(k, "^"))] = v
	}
	out := map[string]*partSound{}
	for _, id := range ids {
		id = strings.ToUpper(strings.TrimPrefix(strings.TrimSpace(id), "^"))
		if id == "" {
			continue
		}
		ps, done := partSounds.m[id]
		if !done {
			var list []string
			if sc := upper[id]; sc != "" {
				list = append(list, normGamePath(sc))
			}
			ps, _ = soundOfScenes(list)
			if ps == nil && (wallPartRe.MatchString(id) || alkPartRe.MatchString(id) || lndPartRe.MatchString(id)) {
				if partSounds.files == nil {
					for _, f := range allGameFiles() {
						partSounds.files = append(partSounds.files, normGamePath(f))
					}
				}
				if props := corvettePropScenes(id, partSounds.files); len(props) > 0 {
					var some bool
					ps, some = soundOfScenes(props)
					if ps != nil {
						ps.Some = some
					}
				}
			}
			partSounds.m[id] = ps
		}
		if ps != nil {
			out[id] = ps
		}
	}
	return out
}

func handleCorvetteSounds(w http.ResponseWriter, r *http.Request) {
	var ids []string
	for _, s := range strings.Split(r.URL.Query().Get("ids"), ",") {
		if s = strings.TrimSpace(s); s != "" && len(ids) < 4000 {
			ids = append(ids, s)
		}
	}
	if _, err := partScenes(); err != nil {
		http.Error(w, "DryDock couldn't read the game's building table", http.StatusNotFound)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{"parts": corvettePartSounds(ids)})
}
