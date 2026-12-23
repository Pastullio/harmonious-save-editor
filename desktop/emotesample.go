package main

// "Save emote files for the developer" (owner 2026-12-22: add any of the player's ~536 animations to the game's
// emote menu, picked in DryDock with a preview on your own traveller). One zip in Exports with the game's emote list
// (metadata/ui/emotemenu.mbin, GcPlayerEmoteList), the player's animation lists (the anim component data and the
// player entity), every animation file under models/common/player/, the quick-menu emote icons and the quick-menu
// tables, plus a list of every .anim.mbin path in the game (names only). Nothing leaves the PC; the owner sends it.

import (
	"encoding/json"
	"net/http"
	"path/filepath"
	"strings"
)

// emoteSampleWants: is this game file one the emote work needs?
func emoteSampleWants(n string) bool {
	n = normGamePath(n)
	switch {
	case strings.HasPrefix(n, "metadata/ui/"):
		b := filepath.Base(n)
		return strings.Contains(b, "emote") || strings.Contains(b, "quickmenu")
	case strings.HasPrefix(n, "models/common/player/"):
		return strings.HasSuffix(n, ".anim.mbin") || strings.HasSuffix(n, ".animcomponent.data.mbin") ||
			(strings.Contains(n, "/playercharacter/") && strings.HasSuffix(n, ".entity.mbin"))
	case strings.HasPrefix(n, "textures/ui/frontend/icons/quickmenu/"):
		return strings.HasSuffix(n, ".dds")
	}
	return false
}

func handleEmoteSample(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	var anims []string
	for _, n := range allGameFiles() {
		if strings.HasSuffix(normGamePath(n), ".anim.mbin") {
			anims = append(anims, normGamePath(n))
		}
	}
	raw, _ := json.Marshal(anims)
	writeSampleZip(w, "Emote files for the developer", "adding the player's animations to the emote menu", emoteSampleWants,
		map[string]json.RawMessage{"all-animations.json": raw})
}
