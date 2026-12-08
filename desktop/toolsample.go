package main

// "Save multi-tool files for the developer" (owner 2026-11-23, for the staff builder and for working out how the game
// picks a multi-tool's parts from its seed): one zip in Exports with the game's multi-tool scenes and descriptor
// lists (which parts a model can have and how often), the player-data tables (the game's table of parts you assemble
// things from is among them), and what the page sends: this save's multi-tools and customisation entries, and the
// owner's own part picks per tool (known pairs of seed and parts). Geometry and textures are left out: they are big
// and the app already reads them. Nothing leaves the PC; the owner sends the zip.

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

// toolSampleWants: is this game file one the multi-tool research needs?
func toolSampleWants(n string) bool {
	n = normGamePath(n)
	switch {
	case strings.HasPrefix(n, "models/common/weapons/multitool/"):
		// materials too (small): they name the layered textures that say which palette colours a staff shows
		return strings.HasSuffix(n, ".scene.mbin") || strings.HasSuffix(n, ".descriptor.mbin") || strings.HasSuffix(n, ".material.mbin")
	case strings.HasSuffix(n, ".texture.mbin"):
		return strings.Contains(n, "multitool") || strings.Contains(n, "staff") || strings.Contains(n, "/weapons/")
	case strings.HasPrefix(n, "metadata/gamestate/playerdata/"):
		return strings.HasSuffix(n, ".mbin")
	case strings.HasPrefix(n, "metadata/reality/tables/"):
		base := filepath.Base(n)
		return strings.Contains(base, "modular") || strings.Contains(base, "weapon") || strings.Contains(base, "customis")
	}
	return false
}

func handleToolSample(w http.ResponseWriter, r *http.Request) {
	var v struct {
		Tools json.RawMessage `json:"tools"`
		Save  json.RawMessage `json:"save"`
	}
	if !sampleBody(w, r, &v) {
		return
	}
	writeSampleZip(w, "Multi-tool files for the developer", "the staff builder, and how the game picks a multi-tool's parts from its seed", toolSampleWants,
		map[string]json.RawMessage{"my-tools.json": v.Tools, "save-multitools.json": v.Save})
}

// shipSampleWants: is this game file one the ship builder needs? (owner 2026-11-24: build a ship like a multi-tool.)
// Scenes, descriptor lists and materials of the starships (not corvette parts, freighters or frigates: many, and
// not built this way), the layered-texture lists that say which palette colours a ship shows, and the same tables
// as the multi-tool zip (the game's ship builder slots and parts are in modularcustomisationdatatable).
func shipSampleWants(n string) bool {
	n = normGamePath(n)
	switch {
	case strings.HasPrefix(n, "models/common/spacecraft/"):
		if strings.Contains(n, "/biggs/") || strings.Contains(n, "/industrial/") || strings.Contains(n, "/frigates/") || strings.Contains(n, "/commonparts/") {
			return false
		}
		// animations and what plays them (owner 2026-12-08: moving parts in Blender), and the haulers' geometry
		// (the Iron Vulture's turbine sat under the hull: `ridesJoint` needs checking on the real files)
		if strings.HasSuffix(n, ".anim.mbin") || strings.HasSuffix(n, ".entity.mbin") {
			return true
		}
		if strings.Contains(n, "/dropships/") && strings.Contains(n, ".geometry.") {
			return true
		}
		return strings.HasSuffix(n, ".scene.mbin") || strings.HasSuffix(n, ".descriptor.mbin") || strings.HasSuffix(n, ".material.mbin")
	case strings.HasSuffix(n, ".texture.mbin"):
		return strings.Contains(n, "/spacecraft/") && !strings.Contains(n, "/biggs/") && !strings.Contains(n, "/industrial/") && !strings.Contains(n, "/frigates/")
	case strings.HasSuffix(n, ".dds"):
		// the starships' shared paint pictures and their layers (owner 2026-12-08: colours changed in Blender didn't
		// show on his ships), shrunk to 1024 px; not their masks and normals
		return (strings.HasPrefix(n, "textures/common/spacecraft/fighters/shared/") || strings.HasPrefix(n, "textures/common/spacecraft/shared/")) &&
			!strings.Contains(n, ".masks.") && !strings.Contains(n, ".normal.")
	case strings.HasPrefix(n, "metadata/gamestate/playerdata/"):
		return strings.HasSuffix(n, ".mbin")
	case strings.HasPrefix(n, "metadata/reality/tables/"):
		base := filepath.Base(n)
		return strings.Contains(base, "modular") || strings.Contains(base, "customis") || strings.Contains(base, "ship")
	}
	return false
}

func handleShipSample(w http.ResponseWriter, r *http.Request) {
	var v struct {
		Ships json.RawMessage `json:"ships"`
		Save  json.RawMessage `json:"save"`
	}
	if !sampleBody(w, r, &v) {
		return
	}
	writeSampleZip(w, "Ship files for the developer", "the ship builder: which parts a ship can have and how a save records them", shipSampleWants,
		map[string]json.RawMessage{"my-ships.json": v.Ships, "save-ships.json": v.Save}, paintReport()...)
}

func sampleBody(w http.ResponseWriter, r *http.Request, v any) bool {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return false
	}
	if _, err := openGamePaks(); err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return false
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 64<<20)).Decode(v); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return false
	}
	return true
}

// paintReport: how the starships' shared paint pictures take a colour here: each layer's picture, whether it decodes,
// its size and how much of it is see-through, and whether a test paint changes the colour picture at all.
func paintReport() []string {
	out := []string{"", "Paint check (a test look: Paint and Undercoat in green):"}
	look := &travLook{}
	for _, p := range []string{"Paint", "Undercoat"} {
		for _, a := range []string{"Primary", "Alternative1", "Alternative2", "Alternative3", "Alternative4"} {
			look.Colours = append(look.Colours, struct {
				Palette string     `json:"p"`
				Alt     string     `json:"a"`
				Colour  [4]float64 `json:"c"`
			}{p, a, [4]float64{0, 0.8, 0, 1}})
		}
	}
	for _, stem := range []string{"fighters/shared/primary", "fighters/shared/secondary", "fighters/shared/tertiary", "fighters/shared/trims", "fighters/shared/hqtrim_primary", "shared/undermetal.base"} {
		diffuse := "textures/common/spacecraft/" + stem + ".dds"
		raw, err := gameFile(strings.SplitN(diffuse, ".", 2)[0] + ".texture.mbin")
		line := diffuse + ":"
		if err != nil {
			out = append(out, line+" no .texture.mbin")
			continue
		}
		for _, ly := range parseProceduralTexture(raw) {
			for _, t := range ly.texs {
				b, err := gameFile(t.file)
				if err != nil {
					out = append(out, fmt.Sprintf("  %s/%s %s %s/%s: %v", ly.group, ly.name, t.name, t.palette, t.alt, err))
					continue
				}
				fourcc := ""
				if len(b) > 88 {
					fourcc = string(b[84:88])
				}
				img, err := decodeDDS(shrinkDDS(b, 1024))
				if err != nil {
					out = append(out, fmt.Sprintf("  %s/%s %s %s/%s %s %d bytes: doesn't decode: %v", ly.group, ly.name, t.name, t.palette, t.alt, fourcc, len(b), err))
					continue
				}
				clear, n := 0, 0
				for i := 3; i < len(img.Pix); i += 4 * 9 {
					n++
					if img.Pix[i] < 8 {
						clear++
					}
				}
				out = append(out, fmt.Sprintf("  %s/%s %s %s/%s %s %dx%d, %d%% see-through, override %v %.2f", ly.group, ly.name, t.name, t.palette, t.alt, fourcc,
					img.Rect.Dx(), img.Rect.Dy(), clear*100/max(n, 1), t.override, t.avg))
			}
		}
		painted := layeredColour(diffuse, look)
		out = append(out, fmt.Sprintf("  painted: %v", painted != nil))
	}
	return out
}

func writeSampleZip(w http.ResponseWriter, title, what string, wants func(string) bool, extra map[string]json.RawMessage, notes ...string) {
	var list []string
	for _, n := range allGameFiles() {
		if wants(n) {
			list = append(list, n)
		}
	}
	sort.Strings(list)
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	report := []string{"Editor version: " + appVersion, "For: " + what, "", "Game files:"}
	kept := 0
	for _, n := range list {
		b, err := gameFile(n)
		if err != nil {
			report = append(report, n+": "+err.Error())
			continue
		}
		if strings.HasSuffix(n, ".dds") {
			b = shrinkDDS(b, 1024)
		}
		if f, err := zw.Create(n); err == nil {
			f.Write(b)
			kept++
			report = append(report, n)
		}
	}
	for name, raw := range extra {
		if len(raw) > 0 {
			if f, err := zw.Create(name); err == nil {
				f.Write(raw)
			}
		}
	}
	report = append(report, notes...)
	if f, err := zw.Create("about.txt"); err == nil {
		f.Write([]byte(strings.Join(report, "\r\n")))
	}
	zw.Close()
	dir := exportsDir()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	p := filepath.Join(dir, title+" "+time.Now().Format("2006-01-02 1504")+".zip")
	for n := 2; fileExists(p); n++ {
		p = strings.TrimSuffix(p, ".zip") + " (" + strconv.Itoa(n) + ").zip"
	}
	if err := atomicWrite(p, buf.Bytes()); err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	_ = revealFile(p)
	writeJSON(w, map[string]any{"path": p, "files": kept, "size": buf.Len()})
}
