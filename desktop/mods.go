package main

// The Mods page (owner 2026-12-20: the camera mod was hidden in Settings and the quiet parts mod in Shipwright):
// GET /api/mods lists the game's mods folder, so the page can show the other mods next to DryDock's own and warn
// when another one also changes the camera settings (the game takes one copy of a file); POST ?reveal=1 opens it.

import (
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type otherMod struct {
	Name     string `json:"name"`
	Files    int    `json:"files"`
	Camera   bool   `json:"camera"`   // holds its own GCCAMERAGLOBALS.GLOBAL.MBIN
	Gameplay bool   `json:"gameplay"` // holds its own GCGAMEPLAYGLOBALS.GLOBAL.MBIN (the flashlight mod's file)
	Hud      bool   `json:"hud"`      // holds its own centre dot or aiming circle (CROSSHAIRDOT.DDS, CROSSHAIR.DDS)
}

func hudFileName(n string) bool {
	for _, f := range []string{"CROSSHAIRDOT.DDS", "BOLTCASTER.DOT.DDS", "OUTERCROSSHAIRSMALL.DDS", "OUTERCROSSHAIRLARGE.DDS"} {
		if strings.EqualFold(n, f) {
			return true
		}
	}
	return false
}

func modsFolder() (string, bool) {
	banks := gameBanks()
	if banks == "" {
		return "", false
	}
	return filepath.Join(filepath.Dir(banks), "MODS"), true
}

// the mods in dir that aren't DryDock's, by folder name (a loose file counts as its own mod)
func otherMods(dir string) []otherMod {
	ents, err := os.ReadDir(dir)
	if err != nil {
		return []otherMod{}
	}
	out := []otherMod{}
	for _, e := range ents {
		name := e.Name()
		if name == cameraModName || name == quietModName || name == emoteModName || name == torchModName || strings.HasPrefix(name, ".") || strings.HasSuffix(name, ".new") || strings.HasSuffix(name, ".old") {
			continue
		}
		m := otherMod{Name: name}
		if !e.IsDir() {
			m.Files = 1
			m.Camera = strings.EqualFold(name, "GCCAMERAGLOBALS.GLOBAL.MBIN")
			m.Gameplay = strings.EqualFold(name, "GCGAMEPLAYGLOBALS.GLOBAL.MBIN")
			out = append(out, m)
			continue
		}
		seen := 0
		filepath.WalkDir(filepath.Join(dir, name), func(p string, d fs.DirEntry, err error) error {
			if err != nil {
				return nil
			}
			if seen++; seen > 20000 {
				return filepath.SkipAll
			}
			if !d.IsDir() {
				m.Files++
				if strings.EqualFold(d.Name(), "GCCAMERAGLOBALS.GLOBAL.MBIN") {
					m.Camera = true
				}
				if strings.EqualFold(d.Name(), "GCGAMEPLAYGLOBALS.GLOBAL.MBIN") {
					m.Gameplay = true
				}
				if hudFileName(d.Name()) {
					m.Hud = true
				}
			}
			return nil
		})
		out = append(out, m)
	}
	sort.Slice(out, func(i, j int) bool { return strings.ToLower(out[i].Name) < strings.ToLower(out[j].Name) })
	return out
}

func handleMods(w http.ResponseWriter, r *http.Request) {
	dir, found := modsFolder()
	if r.Method == http.MethodPost && r.URL.Query().Get("reveal") == "1" {
		if !found {
			http.Error(w, "DryDock couldn't find No Man's Sky on this PC", http.StatusNotFound)
			return
		}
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
	if r.Method != http.MethodGet {
		http.Error(w, "use GET", http.StatusMethodNotAllowed)
		return
	}
	out := map[string]any{"found": found, "folder": dir, "running": gameRunning(), "others": []otherMod{}}
	if found {
		out["others"] = otherMods(dir)
	}
	writeJSON(w, out)
}
