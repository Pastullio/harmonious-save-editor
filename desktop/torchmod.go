package main

// Path of Light, the flashlight mod (owner 2026-12-29, named 2026-12-30; from "more mods": flashlight brightness and colour). Like the camera mod it copies
// this PC's own gameplay settings (gcgameplayglobals.global.mbin, GcGameplayGlobals 0x2A047E72ABA68A0A, layout from
// libMBIN 2026-11-26) into GAMEDATA\MODS\HarmoniousDryDock_Torch with torchmod.json beside it, changing only:
//
//   TorchColour 0x0D20 (Colour: r, g, b, a floats)         the beam's colour
//   TorchStrength 0x1BC8, TorchDimStrength 0x1B84,          brightness, multiplied
//   UndergroundTorchStrength 0x1BF8, UnderwaterTorchStrengthMax 0x1C08
//   TorchFoV 0x1B90, TorchDimFoV 0x1B80,                    beam width, multiplied
//   UndergroundTorchFoV 0x1BF4, UnderwaterTorchFoV 0x1C04
//   TorchDisabledInTheDay 0x1CB8 (bool)                     cleared when it should work in daylight too
//
// Every field read must look like what it should be (a positive float under 1e5, an angle under 180, colour channels
// 0-10, a 0/1 byte), else nothing is written. NOT yet seen on a real file or in the game.
//
//   GET /api/torchmod {found, folder, running, on, choice, stale}; POST {colour, bright, width, day} (nothing changed
//   removes it); POST ?reveal=1 opens the folder

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

const (
	torchModName      = "HarmoniousDryDock_Torch"
	torchManifest     = "torchmod.json"
	gameplayGlobalsID = 0x2A047E72ABA68A0A
	ggData            = 0x20
	ggSize            = 0x1CBF
)

const (
	ggTorchColour      = 0x0D20
	ggTorchDimFoV      = 0x1B80
	ggTorchDimStrength = 0x1B84
	ggTorchFoV         = 0x1B90
	ggTorchStrength    = 0x1BC8
	ggUndergroundFoV   = 0x1BF4
	ggUndergroundStr   = 0x1BF8
	ggUnderwaterFoV    = 0x1C04
	ggUnderwaterStrMax = 0x1C08
	ggTorchDisabledDay = 0x1CB8
)

var (
	torchStrengths = []int{ggTorchStrength, ggTorchDimStrength, ggUndergroundStr, ggUnderwaterStrMax}
	torchFoVs      = []int{ggTorchFoV, ggTorchDimFoV, ggUndergroundFoV, ggUnderwaterFoV}
	hexColour      = regexp.MustCompile(`^#[0-9a-fA-F]{6}$`)
)

type torchChoice struct {
	Colour string  `json:"colour,omitempty"` // "#rrggbb", "" = the game's own
	Bright float64 `json:"bright,omitempty"` // 0.5-3, 0 or 1 = unchanged
	Width  float64 `json:"width,omitempty"`  // 0.6-1.8, 0 or 1 = unchanged
	Day    bool    `json:"day,omitempty"`    // works in daylight too
}

func torchMul(v, lo, hi float64) float64 {
	if v == 0 {
		return 1
	}
	return math.Max(lo, math.Min(hi, v))
}
func (c torchChoice) bright() float64 { return torchMul(c.Bright, 0.5, 3) }
func (c torchChoice) width() float64  { return torchMul(c.Width, 0.6, 1.8) }
func (c torchChoice) any() bool {
	return hexColour.MatchString(c.Colour) || math.Abs(c.bright()-1) > 0.005 || math.Abs(c.width()-1) > 0.005 || c.Day
}

type torchMod struct {
	By     string            `json:"by"`
	Made   string            `json:"made"`
	Stamp  map[string]string `json:"stamp"`
	Choice torchChoice       `json:"choice"`
	Files  []string          `json:"files"`
}

func gameplayGlobalsPath() string {
	for _, f := range allGameFiles() {
		if n := normGamePath(f); strings.HasSuffix(n, "gcgameplayglobals.global.mbin") {
			return n
		}
	}
	return ""
}

type ggFile struct{ b []byte }

func (g ggFile) f(p int) float64 {
	return float64(math.Float32frombits(binary.LittleEndian.Uint32(g.b[ggData+p:])))
}
func (g ggFile) set(p int, v float64) {
	binary.LittleEndian.PutUint32(g.b[ggData+p:], math.Float32bits(float32(v)))
}

func patchGameplayGlobals(b []byte, ch torchChoice) ([]byte, error) {
	bad := errors.New("the game's flashlight settings aren't laid out as expected")
	if _, err := openMbin(b, gameplayGlobalsID, "The game's gameplay settings"); err != nil {
		return nil, err
	}
	if len(b) < ggData+ggSize {
		return nil, errors.New("the game's gameplay settings are shorter than this layout")
	}
	g := ggFile{append([]byte(nil), b...)}
	for _, p := range torchStrengths {
		if v := g.f(p); !sane(v) || v < 0 || v > 1e5 {
			return nil, bad
		}
	}
	for _, p := range torchFoVs {
		if v := g.f(p); !sane(v) || v <= 0 || v >= 180 {
			return nil, bad
		}
	}
	for k := 0; k < 4; k++ {
		if v := g.f(ggTorchColour + k*4); !sane(v) || v < 0 || v > 10 {
			return nil, bad
		}
	}
	if d := g.b[ggData+ggTorchDisabledDay]; d > 1 {
		return nil, bad
	}
	if hexColour.MatchString(ch.Colour) {
		// keep the game's brightness in the colour: its largest channel stays where it was
		peak := math.Max(g.f(ggTorchColour), math.Max(g.f(ggTorchColour+4), g.f(ggTorchColour+8)))
		if peak <= 0 {
			peak = 1
		}
		for k := 0; k < 3; k++ {
			n, _ := strconv.ParseUint(ch.Colour[1+k*2:3+k*2], 16, 8)
			g.set(ggTorchColour+k*4, float64(n)/255*peak)
		}
	}
	for _, p := range torchStrengths {
		g.set(p, g.f(p)*ch.bright())
	}
	for _, p := range torchFoVs {
		g.set(p, math.Min(170, g.f(p)*ch.width()))
	}
	if ch.Day {
		g.b[ggData+ggTorchDisabledDay] = 0
	}
	return g.b, nil
}

func torchModDir() (string, error) {
	banks := gameBanks()
	if banks == "" {
		return "", errors.New("DryDock couldn't find No Man's Sky on this PC")
	}
	return filepath.Join(filepath.Dir(banks), "MODS", torchModName), nil
}

func readTorchMod(dir string) (*torchMod, error) {
	b, err := os.ReadFile(filepath.Join(dir, torchManifest))
	if err != nil {
		return nil, err
	}
	var m torchMod
	if err := json.Unmarshal(b, &m); err != nil {
		return nil, err
	}
	return &m, nil
}

func writeTorchMod(ch torchChoice) (*torchMod, string, error) {
	dir, err := torchModDir()
	if err != nil {
		return nil, "", err
	}
	if _, err := os.Stat(dir); err == nil {
		if _, err := readTorchMod(dir); err != nil {
			return nil, dir, errors.New("the folder " + dir + " exists but wasn't made by DryDock, so it's left alone")
		}
	}
	if !ch.any() {
		return nil, dir, os.RemoveAll(dir)
	}
	src := gameplayGlobalsPath()
	if src == "" {
		return nil, dir, errors.New("DryDock couldn't find the game's gameplay settings in its files")
	}
	b, err := gameFile(src)
	if err != nil {
		return nil, dir, err
	}
	out, err := patchGameplayGlobals(b, ch)
	if err != nil {
		return nil, dir, err
	}
	rel := strings.ToUpper(src)
	tmp := dir + ".new"
	os.RemoveAll(tmp)
	p := filepath.Join(tmp, filepath.FromSlash(rel))
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return nil, dir, err
	}
	if err := os.WriteFile(p, out, 0o644); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	m := &torchMod{By: "Harmonious DryDock", Made: time.Now().Format(time.RFC3339), Stamp: gameStamp(), Choice: ch, Files: []string{rel}}
	sort.Strings(m.Files)
	mb, _ := json.MarshalIndent(m, "", "  ")
	if err := os.WriteFile(filepath.Join(tmp, torchManifest), mb, 0o644); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	os.RemoveAll(dir)
	if err := os.Rename(tmp, dir); err != nil {
		os.RemoveAll(tmp)
		return nil, dir, err
	}
	return m, dir, nil
}

func handleTorchMod(w http.ResponseWriter, r *http.Request) {
	dir, err := torchModDir()
	if r.Method == http.MethodGet {
		out := map[string]any{"found": err == nil, "folder": dir, "running": gameRunning()}
		if err == nil {
			if m, e := readTorchMod(dir); e == nil {
				out["on"], out["choice"] = true, m.Choice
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
	if r.URL.Query().Get("reveal") == "1" {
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
	var ch torchChoice
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<16)).Decode(&ch); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}
	m, dir, err := writeTorchMod(ch)
	if err != nil {
		http.Error(w, err.Error(), http.StatusUnprocessableEntity)
		return
	}
	writeJSON(w, map[string]any{"ok": true, "on": m != nil, "folder": dir, "running": gameRunning()})
}
