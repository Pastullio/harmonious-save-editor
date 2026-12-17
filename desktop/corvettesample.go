package main

// Corvette part files for the developer (owner 2026-12-17: "show which parts make sounds in-game … in the SHIPWRIGHT
// Build Check window"). A part's sounds are thought to sit in the .entity.mbin files its scene attaches, as event
// names such as "Swarm_Hive_Lp" (seen in the starship files). Nobody has looked at the corvette parts' own files
// yet, so this zip collects them: the building tables, every corvette part's scene, the scenes and entity files in
// the folders those scenes live in (no geometry or textures), also the scenes of every other part on the save's corvettes, and a "Sound check" in about.txt listing, per part,
// the entity files its scene names and the words inside them, so what makes a sound can be read straight off.

import (
	"encoding/json"
	"net/http"
	"path"
	"regexp"
	"sort"
	"strings"
)

// corvetteSceneDirs: the folders holding the corvette parts' scenes (part IDs starting B_, plus any part in used,
// the IDs on the save's corvettes: base and station parts can be put on a corvette too, and the owner hears those
// more), and part ID → scene.
func corvetteSceneDirs(used ...string) (map[string]bool, map[string]string) {
	want := map[string]bool{}
	for _, id := range used {
		want[strings.ToUpper(strings.TrimPrefix(id, "^"))] = true
	}
	dirs, scenes := map[string]bool{}, map[string]string{}
	m, err := partScenes()
	if err != nil {
		return dirs, scenes
	}
	for id, sc := range m {
		u := strings.ToUpper(strings.TrimPrefix(id, "^"))
		if !(strings.HasPrefix(u, "B_") || want[u]) || sc == "" {
			continue
		}
		sc = normGamePath(sc)
		scenes[id] = sc
		dirs[path.Dir(sc)] = true
	}
	return dirs, scenes
}

func corvetteSampleWants(dirs map[string]bool, files ...map[string]bool) func(string) bool {
	return func(n string) bool {
		n = normGamePath(n)
		for _, f := range files {
			if f[n] {
				return true
			}
		}
		if n == normGamePath(objectsTableFile) || n == normGamePath(partsTableFile) {
			return true
		}
		if strings.HasPrefix(n, "metadata/audio/") && strings.HasSuffix(n, ".mbin") {
			return true
		}
		if !(strings.HasSuffix(n, ".scene.mbin") || strings.HasSuffix(n, ".entity.mbin") || strings.HasSuffix(n, ".descriptor.mbin")) {
			return false
		}
		for d := path.Dir(n); d != "." && d != "/" && d != ""; d = path.Dir(d) {
			if dirs[d] {
				return true
			}
		}
		return false
	}
}

var (
	entityRefRe = regexp.MustCompile(`(?i)[a-z0-9_/\\.-]+\.entity\.mbin`)
	sceneRefRe  = regexp.MustCompile(`(?i)[a-z0-9_/\\.-]+\.scene\.mbin`)
	wordRe      = regexp.MustCompile(`[A-Za-z][A-Za-z0-9_]{3,}`)
)

// soundCheck: per corvette part, the entity files its scene (and the scenes it pulls in, one level) names, and the
// words in each entity file. A line is marked "SOUND?" when a word looks like a sound event (loop, play, audio…).
//
// A station decoration's placement scene (sta_22_placement) only holds the snap point and an entity; the model the
// game draws is the scene beside it without "_placement" (sta_22, which pulls in models/space/poi/crystal), so that
// one is walked too (owner 2026-12-17: STA_22 "Condensed Stellar Ice" is loud, and its first zip held no sound).
// Every scene and entity file walked is added to walked (when not nil), so the zip carries them wherever they live.
func soundCheck(scenes map[string]string, walked ...map[string]bool) []string {
	ids := make([]string, 0, len(scenes))
	for id := range scenes {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	soundy := regexp.MustCompile(`(?i)(_lp$|_lp_|loop|^play|audio|sound|_amb|ambient|hum|engine|^pl_|^settlement_|^station_|^spacestation)`)
	words := map[string][]string{} // entity file → words
	entityWords := func(e string) []string {
		if w, ok := words[e]; ok {
			return w
		}
		b, err := gameFile(e)
		var out []string
		if err == nil {
			seen := map[string]bool{}
			for _, m := range wordRe.FindAll(b, -1) {
				s := string(m)
				if !seen[s] {
					seen[s] = true
					out = append(out, s)
				}
				if len(out) >= 60 {
					break
				}
			}
		} else {
			out = []string{"(couldn't read: " + err.Error() + ")"}
		}
		words[e] = out
		return out
	}
	entitiesOf := func(sc string) []string {
		set := map[string]bool{}
		seen := map[string]bool{}
		var walk func(string, int)
		walk = func(sc string, depth int) { // referenced scenes, three levels down
			if seen[sc] || depth > 3 {
				return
			}
			seen[sc] = true
			b, err := gameFile(sc)
			if err != nil {
				return
			}
			for _, w := range walked {
				w[sc] = true
			}
			for _, m := range entityRefRe.FindAll(b, -1) {
				e := normGamePath(string(m))
				set[e] = true
				for _, w := range walked {
					w[e] = true
				}
			}
			for _, m := range sceneRefRe.FindAll(b, -1) {
				walk(normGamePath(string(m)), depth+1)
			}
		}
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
	lines := []string{"", "Sound check (corvette parts, " + itoa(len(ids)) + "):"}
	withSound := 0
	for _, id := range ids {
		sc := scenes[id]
		ents := entitiesOf(sc)
		mark := ""
		var detail []string
		for _, e := range ents {
			ws := entityWords(e)
			var hits []string
			for _, w := range ws {
				if soundy.MatchString(w) {
					hits = append(hits, w)
				}
			}
			if len(hits) > 0 {
				mark = " SOUND?"
			}
			detail = append(detail, "    "+e+": "+strings.Join(ws, " "))
		}
		if mark != "" {
			withSound++
		}
		lines = append(lines, strings.TrimPrefix(id, "^")+mark+"  "+sc)
		lines = append(lines, detail...)
	}
	lines[1] = "Sound check (corvette parts: " + itoa(len(ids)) + ", " + itoa(withSound) + " with a word that looks like a sound):"
	return lines
}

func handleCorvetteSample(w http.ResponseWriter, r *http.Request) {
	var v struct {
		Builds json.RawMessage `json:"builds"`
	}
	if !sampleBody(w, r, &v) {
		return
	}
	var builds []struct {
		Parts map[string]int `json:"parts"`
	}
	_ = json.Unmarshal(v.Builds, &builds)
	var used []string
	for _, b := range builds {
		for id := range b.Parts {
			used = append(used, id)
		}
	}
	dirs, scenes := corvetteSceneDirs(used...)
	if len(scenes) == 0 {
		http.Error(w, "DryDock couldn't read the game's corvette parts table", http.StatusNotFound)
		return
	}
	partsJSON, _ := json.Marshal(scenes)
	walked := map[string]bool{}
	notes := soundCheck(scenes, walked)
	writeSampleZip(w, "Corvette files for the developer", "which corvette parts make sounds in the game (Shipwright's Build check)", corvetteSampleWants(dirs, walked),
		map[string]json.RawMessage{"my-corvettes.json": v.Builds, "part-scenes.json": partsJSON}, notes...)
}
