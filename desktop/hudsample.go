package main

// "Save HUD files for the developer" (owner 2026-12-23, a player's requests for Harmonious Lens: hide the white dot in
// the middle of the screen (and the black one that shows with a mouse), and the ship's aiming circle, which comes into
// view when free look is turned right round). Both are pictures in the game's files, swapped for see-through ones by a
// mod; which files they are isn't known yet. One zip in Exports with the HUD and reticle-looking pictures under
// textures/ui/, the UI globals, and the names of every picture under textures/ui/ (names only), so the right ones can
// be found. Nothing leaves the PC; the owner sends it.

import (
	"encoding/json"
	"net/http"
	"path/filepath"
	"regexp"
	"strings"
)

var hudWords = regexp.MustCompile(`reticle|crosshair|cursor|dot|aim|target|hud|centre|center|pointer|ring|circle`)

// hudSampleWants: is this game file one the reticle work needs?
func hudSampleWants(n string) bool {
	n = normGamePath(n)
	b := filepath.Base(n)
	switch {
	case strings.HasPrefix(n, "textures/ui/hud/"):
		return strings.HasSuffix(n, ".dds")
	case strings.HasPrefix(n, "textures/ui/"):
		return strings.HasSuffix(n, ".dds") && hudWords.MatchString(b)
	case strings.HasPrefix(n, "gcdata/") || strings.HasPrefix(n, "metadata/ui/"):
		return strings.HasSuffix(b, ".mbin") && (strings.Contains(b, "hud") || strings.Contains(b, "reticle") ||
			b == "gcuiglobals.global.mbin" || b == "gcuisurvivalglobals.global.mbin")
	}
	return false
}

func handleHudSample(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	var pics []string
	for _, n := range allGameFiles() {
		if g := normGamePath(n); strings.HasPrefix(g, "textures/ui/") {
			pics = append(pics, g)
		}
	}
	raw, _ := json.Marshal(pics)
	writeSampleZip(w, "HUD files for the developer", "hiding the centre dot and the ship's aiming circle", hudSampleWants,
		map[string]json.RawMessage{"all-ui-pictures.json": raw})
}
