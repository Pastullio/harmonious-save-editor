package main

import (
	"os"
	"testing"
)

// HSE_TEST_PALETTES=<customisationcolourpalettes.mbin> reads a real table
func TestParseColourPalettes(t *testing.T) {
	if swatchName("UI_PAINT_RED_DARK") != "Dark red" || swatchName("UI_PAINT_GREY") != "Grey" {
		t.Fatal("swatch names", swatchName("UI_PAINT_RED_DARK"))
	}
	f := os.Getenv("HSE_TEST_PALETTES")
	if f == "" {
		t.Skip("HSE_TEST_PALETTES not set")
	}
	b, err := os.ReadFile(f)
	if err != nil {
		t.Fatal(err)
	}
	p, err := parseColourPalettes(b)
	if err != nil {
		t.Fatal(err)
	}
	ship, metal := p["SHIP"], p["SHIP_METALLIC"]
	if len(ship) != 20 || len(metal) != 20 || len(p) != 18 {
		t.Fatalf("SHIP %d, SHIP_METALLIC %d, palettes %d", len(ship), len(metal), len(p))
	}
	// the owner's fabricator fighter wore #3e6f70 (dark cyan) and #803939 (dark red)
	if ship[0].Name != "Red" || ship[14].Name != "Dark cyan" || ship[19].Name != "Grey" {
		t.Fatalf("SHIP swatches %+v", ship)
	}
	if ship[8].Name != "Pale yellow" || ship[18].Name != "Bright yellow" {
		t.Fatalf("the two yellows: %q, %q", ship[8].Name, ship[18].Name)
	}
	t.Logf("SHIP %+v", ship)
}
