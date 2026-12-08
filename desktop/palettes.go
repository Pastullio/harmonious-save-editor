package main

import (
	"errors"
	"math"
	"net/http"
	"strings"
	"sync"
)

// The colours the game's own colour picker offers (owner 2026-12-08: colours picked on Blender's colour wheel came
// out as the nearest swatch in the game). customisationcolourpalettes.mbin (GcCustomisationColourPalettes) holds, after
// one palette ID per customisation type (0x10 each from 0x20: PLAYER, VEHICLE, NULL, SHIP ×6, BIKE…), a list of
// palettes of 0x440: 64 colours (float4) at 0, a count at 0x400, two lists at 0x410/0x420 (other names; the swatch
// names, 0x20 each, UI_PAINT_RED…) and the palette's ID at 0x430 (SHIP, SHIP_METALLIC, FREIGHTER…). A palette offers as
// many swatches as it has names. Checked on the owner's game 2026-12-08: a fabricator-built fighter's saved colours
// are all SHIP swatches, a ship with PaletteID ^SHIP_METALLIC's are SHIP_METALLIC ones.
const colourPalettesFile = "metadata/gamestate/playerdata/customisationcolourpalettes.mbin"
const colourPalettesGUID = 0x4F31BCBFA4415B14

type swatch struct {
	Name string     `json:"name"`
	RGB  [3]float64 `json:"rgb"`
}

func parseColourPalettes(b []byte) (map[string][]swatch, error) {
	m, err := openMbin(b, colourPalettesGUID, "customisationcolourpalettes.mbin")
	if err != nil {
		return nil, err
	}
	p := 0x20
	for p < 0x20+0x10*64 && m.ok(p, 1) && m.d[p] >= 'A' && m.d[p] <= 'Z' {
		p += 0x10 // the palette ID of each customisation type
	}
	a, n := m.list(p)
	if n < 1 || n > 64 || !m.ok(a, n*0x440) {
		return nil, errors.New("customisationcolourpalettes.mbin: no palettes where expected")
	}
	out := map[string][]swatch{}
	for k := 0; k < n; k++ {
		e := a + k*0x440
		id := m.fstr(e+0x430, 0x10)
		if id == "" || strings.ToUpper(id) != id {
			return nil, errors.New("customisationcolourpalettes.mbin: a palette has no ID")
		}
		na, nn := m.list(e + 0x420)
		if nn > 64 || (nn > 0 && !m.ok(na, nn*0x20)) {
			return nil, errors.New("customisationcolourpalettes.mbin: odd swatch names")
		}
		sw := make([]swatch, 0, nn)
		seen := map[string]int{}
		first := map[string][3]float64{}
		for j := 0; j < nn; j++ {
			var c [3]float64
			for q := 0; q < 3; q++ {
				v := float64(m.f32(e + j*0x10 + q*4))
				if math.IsNaN(v) || v < -0.01 || v > 4 {
					return nil, errors.New("customisationcolourpalettes.mbin: a colour out of range")
				}
				c[q] = math.Round(math.Min(1, math.Max(0, v))*1e6) / 1e6
			}
			name := swatchName(m.fstr(na+j*0x20, 0x20))
			if seen[name]++; seen[name] > 1 {
				name = twinName(name, first[name], c) // the ship palette names two yellows alike
			} else {
				first[name] = c
			}
			sw = append(sw, swatch{name, c})
		}
		out[id] = sw
	}
	return out, nil
}

// a second swatch with the same name, told apart by how it looks beside the first
func twinName(name string, a, b [3]float64) string {
	base := strings.TrimPrefix(name, "Dark ")
	lum := func(c [3]float64) float64 { return 0.3*c[0] + 0.59*c[1] + 0.11*c[2] }
	sat := func(c [3]float64) float64 { return math.Max(c[0], math.Max(c[1], c[2])) - math.Min(c[0], math.Min(c[1], c[2])) }
	switch {
	case lum(b) > lum(a) && sat(b) < sat(a):
		return "Pale " + strings.ToLower(base)
	case lum(b) > lum(a):
		return "Bright " + strings.ToLower(base)
	default:
		return "Deep " + strings.ToLower(base)
	}
}

// UI_PAINT_RED_DARK -> "Dark red"
func swatchName(id string) string {
	s := strings.ToLower(strings.TrimPrefix(strings.TrimPrefix(id, "UI_PAINT_"), "FREIGHT_"))
	dark := strings.HasSuffix(s, "_dark")
	s = strings.ReplaceAll(strings.TrimSuffix(s, "_dark"), "_", " ")
	if dark {
		s = "dark " + s
	}
	if s == "" {
		return "Colour"
	}
	return strings.ToUpper(s[:1]) + s[1:]
}

var palCache struct {
	sync.Mutex
	pals map[string][]swatch
}

func gamePalettes() (map[string][]swatch, error) {
	palCache.Lock()
	defer palCache.Unlock()
	if palCache.pals != nil {
		return palCache.pals, nil
	}
	b, err := gameFile(colourPalettesFile)
	if err != nil {
		return nil, err
	}
	p, err := parseColourPalettes(b)
	if err != nil {
		return nil, err
	}
	palCache.pals = p
	return p, nil
}

// shipPaletteID: the palette a ship's colours come from (its PaletteID, SHIP when unset)
func shipPaletteID(look *travLook) string {
	if look != nil {
		if id := strings.ToUpper(strings.TrimPrefix(look.Pal, "^")); id != "" {
			return id
		}
	}
	return "SHIP"
}

func shipSwatches(look *travLook) (string, []swatch) {
	pals, err := gamePalettes()
	if err != nil {
		return "", nil
	}
	id := shipPaletteID(look)
	if sw := pals[id]; len(sw) > 0 {
		return id, sw
	}
	return "SHIP", pals["SHIP"]
}

// GET /api/model/palettes -> {palettes: {ID: [{name, rgb}]}} (the game's colour picker swatches)
func handlePalettes(w http.ResponseWriter, r *http.Request) {
	pals, err := gamePalettes()
	if err != nil {
		http.Error(w, err.Error(), http.StatusNotFound)
		return
	}
	writeJSON(w, map[string]any{"palettes": pals})
}
