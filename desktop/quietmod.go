package main

// Quiet parts mod (owner 2026-12-17: "Anyway to toggle the sounds on and off and it happen in-game also?", then "Ok,
// lets add the mod now"). A part's sound can't be switched off in the save, so DryDock writes a small game mod: copies
// of the part's entity files (from this PC's own game, nothing bundled) with the sound taken out ("off": the audio
// component's sound name and any looping sound name emptied) or kept to close range ("near": the audio component's
// hearing distance, normally 90 m and 10,000 m for the space station's crystal, cube and gyroscope, set to
// `quietNearReach`). Since Worlds Part II (5.50) the game loads loose .mbin files from GAMEDATA\MODS\<mod folder>\,
// mirroring the archive's paths, and shows its mod warning while loading. A changed file is that object everywhere in
// the game (the Condensed Stellar Ice uses the floating space crystals' own files), and the mod only takes effect
// when the game starts. `quietManifest` (quietparts.json in the mod folder) keeps the parts, the files and the
// archives' sizes and dates, so a game update is noticed and the mod can be made again from the new files.

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

const (
	quietModName   = "HarmoniousDryDock_QuietParts"
	quietManifest  = "quietparts.json"
	quietNearReach = 15 // metres
)

type quietMod struct {
	By     string            `json:"by"`
	Made   string            `json:"made"`
	Stamp  map[string]string `json:"stamp"`
	Parts  map[string]string `json:"parts"` // part ID -> "off" | "near"
	Files  []string          `json:"files"`
}

func quietModDir() (string, error) {
	banks := gameBanks()
	if banks == "" {
		return "", errors.New("DryDock couldn't find No Man's Sky on this PC")
	}
	return filepath.Join(filepath.Dir(banks), "MODS", quietModName), nil
}

func gameStamp() map[string]string {
	banks := gameBanks()
	names, _ := filepath.Glob(filepath.Join(banks, "*.pak"))
	for i, n := range names {
		names[i] = filepath.Base(n)
	}
	return stampOf(banks, names)
}

func readQuietMod(dir string) (*quietMod, error) {
	b, err := os.ReadFile(filepath.Join(dir, quietManifest))
	if err != nil {
		return nil, err
	}
	var m quietMod
	if err := json.Unmarshal(b, &m); err != nil {
		return nil, err
	}
	return &m, nil
}

// quietEntity: an entity file with its sounds taken out (off) or kept to close range (near); false when nothing changed
func quietEntity(b []byte, mode string) ([]byte, bool) {
	out := append([]byte(nil), b...)
	changed := false
	audioComponents(out, func(d int) {
		v := out[d+0x3C : d+0xBC]
		name := string(v)
		if z := strings.IndexByte(name, 0); z >= 0 {
			name = name[:z]
		}
		if !plainName(name) {
			return
		}
		switch mode {
		case "off":
			for i := range v {
				v[i] = 0
			}
			changed = true
		case "near":
			if r := int32(binary.LittleEndian.Uint32(out[d+0x30:])); r > quietNearReach {
				binary.LittleEndian.PutUint32(out[d+0x30:], quietNearReach)
				changed = true
			}
		}
	})
	if mode == "off" {
		for _, m := range loopNameRe.FindAllIndex(out, -1) {
			for i := m[0]; i < m[1]; i++ {
				out[i] = 0
			}
			changed = true
		}
	}
	return out, changed
}

// partSoundEntities: the entity files that carry a part's sounds (its own scene's, and the prop scenes the game
// picks for inside walls, airlocks and landing gear)
func partSoundEntities(id string, scenes map[string]string, files []string) []string {
	id = strings.ToUpper(strings.TrimPrefix(id, "^"))
	var list []string
	for k, v := range scenes {
		if strings.ToUpper(strings.TrimPrefix(k, "^")) == id {
			list = append(list, normGamePath(v))
		}
	}
	list = append(list, corvettePropScenes(id, files)...)
	set := map[string]bool{}
	for _, sc := range list {
		for _, e := range partEntityFiles(sc) {
			b, err := gameFile(e)
			if err != nil {
				continue
			}
			if n, _, _ := entitySoundsReach(b); len(n) > 0 {
				set[e] = true
			}
		}
	}
	out := make([]string, 0, len(set))
	for e := range set {
		out = append(out, e)
	}
	sort.Strings(out)
	return out
}

// writeQuietMod makes the mod folder afresh for these parts (none: the folder is removed)
func writeQuietMod(parts map[string]string) (*quietMod, string, error) {
	dir, err := quietModDir()
	if err != nil {
		return nil, "", err
	}
	if _, err := os.Stat(dir); err == nil {
		if _, err := readQuietMod(dir); err != nil {
			return nil, dir, errors.New("the folder " + dir + " exists but wasn't made by DryDock, so it's left alone")
		}
	}
	clean := map[string]string{}
	for id, mode := range parts {
		id = strings.ToUpper(strings.TrimPrefix(strings.TrimSpace(id), "^"))
		if id != "" && (mode == "off" || mode == "near") {
			clean[id] = mode
		}
	}
	if len(clean) == 0 {
		return nil, dir, os.RemoveAll(dir)
	}
	scenes, err := partScenes()
	if err != nil {
		return nil, dir, err
	}
	var files []string
	for _, f := range allGameFiles() {
		files = append(files, normGamePath(f))
	}
	want := map[string]string{} // entity file -> mode ("off" wins over "near")
	for id, mode := range clean {
		for _, e := range partSoundEntities(id, scenes, files) {
			if want[e] != "off" {
				want[e] = mode
			}
		}
	}
	tmp := dir + ".new"
	os.RemoveAll(tmp)
	m := &quietMod{By: "Harmonious DryDock", Made: time.Now().Format(time.RFC3339), Stamp: gameStamp(), Parts: clean}
	for e, mode := range want {
		b, err := gameFile(e)
		if err != nil {
			continue
		}
		out, changed := quietEntity(b, mode)
		if !changed {
			continue
		}
		rel := strings.ToUpper(e)
		p := filepath.Join(tmp, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			os.RemoveAll(tmp)
			return nil, dir, err
		}
		if err := os.WriteFile(p, out, 0o644); err != nil {
			os.RemoveAll(tmp)
			return nil, dir, err
		}
		m.Files = append(m.Files, rel)
	}
	sort.Strings(m.Files)
	if len(m.Files) == 0 {
		os.RemoveAll(tmp)
		return nil, dir, errors.New("none of those parts has a sound DryDock can change")
	}
	mb, _ := json.MarshalIndent(m, "", "  ")
	if err := os.WriteFile(filepath.Join(tmp, quietManifest), mb, 0o644); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	if err := os.RemoveAll(dir); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	if err := os.Rename(tmp, dir); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	return m, dir, nil
}

func sameStamp(a, b map[string]string) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}

func handleQuietMod(w http.ResponseWriter, r *http.Request) {
	dir, err := quietModDir()
	if r.Method == http.MethodGet {
		out := map[string]any{"found": err == nil, "folder": dir, "running": gameRunning(), "near": quietNearReach}
		if err == nil {
			if m, e := readQuietMod(dir); e == nil {
				out["on"], out["parts"], out["files"] = true, m.Parts, len(m.Files)
				out["stale"] = !sameStamp(m.Stamp, gameStamp())
			}
		}
		writeJSON(w, out)
		return
	}
	if r.Method != http.MethodPost {
		http.Error(w, "use GET or POST", http.StatusMethodNotAllowed)
		return
	}
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	if r.URL.Query().Get("reveal") != "" {
		p := dir
		if _, e := os.Stat(p); e != nil {
			p = filepath.Dir(dir)
		}
		if e := reveal(p); e != nil {
			http.Error(w, e.Error(), http.StatusInternalServerError)
			return
		}
		writeJSON(w, map[string]any{"ok": true})
		return
	}
	var v struct {
		Parts map[string]string `json:"parts"`
	}
	if e := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&v); e != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}
	m, dir, e := writeQuietMod(v.Parts)
	if e != nil {
		http.Error(w, e.Error(), http.StatusInternalServerError)
		return
	}
	out := map[string]any{"folder": dir, "on": m != nil, "running": gameRunning()}
	if m != nil {
		out["parts"], out["files"] = m.Parts, len(m.Files)
	}
	writeJSON(w, out)
}
