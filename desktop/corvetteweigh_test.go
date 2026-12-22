package main

import (
	"encoding/binary"
	"math"
	"os"
	"testing"
)

func TestParseBuildingCosts(t *testing.T) {
	p := os.Getenv("HSE_TEST_COSTS")
	if p == "" {
		// a made-up table in the layout: two entries
		b := make([]byte, 0x30+2*0x30)
		binary.LittleEndian.PutUint32(b, 0xCCCCCCCC)
		binary.LittleEndian.PutUint64(b[0x10:], costsTableGUID)
		binary.LittleEndian.PutUint64(b[0x20:], 0x10)
		binary.LittleEndian.PutUint32(b[0x28:], 2)
		for i, id := range []string{"S_CONTAINER6", "SERVERSTACK"} {
			e := b[0x30+i*0x30:]
			copy(e, id)
			binary.LittleEndian.PutUint32(e[0x10:], math.Float32bits(float32(0.28-0.1*float64(i))))
			binary.LittleEndian.PutUint32(e[0x1C:], uint32(300+i))
		}
		m := parseBuildingCosts(b)
		if len(m) != 2 || math.Abs(m["S_CONTAINER6"][0]-0.28) > 1e-6 || m["SERVERSTACK"][1] != 301 {
			t.Fatalf("got %v", m)
		}
		return
	}
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	m := parseBuildingCosts(b)
	if len(m) < 100 || m["S_CONTAINER6"][0] <= 0 {
		t.Fatalf("read %d entries, S_CONTAINER6 %v", len(m), m["S_CONTAINER6"])
	}
	t.Logf("%d entries, S_CONTAINER6 %v", len(m), m["S_CONTAINER6"])
}

func TestParseCorvetteHandling(t *testing.T) {
	b := make([]byte, 0x20+0x13C0)
	binary.LittleEndian.PutUint32(b, 0xCCCCCCCC)
	binary.LittleEndian.PutUint64(b[0x10:], spaceshipGlobalsGUID)
	put := func(o int, v float32) { binary.LittleEndian.PutUint32(b[0x20+o:], math.Float32bits(v)) }
	put(0x13B4, 120)
	put(0x13BC, 0.6)
	h := parseCorvetteHandling(b)
	if h == nil || h.MaxBounds != 120 || math.Abs(h.MaxTurnDamping-0.6) > 1e-6 {
		t.Fatalf("got %+v", h)
	}
	binary.LittleEndian.PutUint64(b[0x10:], 1)
	if parseCorvetteHandling(b) != nil {
		t.Fatal("a file of another layout must be refused")
	}
}

func TestCorvetteWeightsReal(t *testing.T) {
	if os.Getenv("HSE_GAME") == "" {
		t.Skip("HSE_GAME not set")
	}
	_, parts := corvetteWeights([]string{"B_STR_AD_Y_NW", "B_COK_D", "STA_22"})
	for k, v := range parts {
		t.Logf("%s %+v", k, v)
	}
	if parts["B_STR_AD_Y_NW"].Tris <= 0 {
		t.Fatal("no triangles read for B_STR_AD_Y_NW")
	}
}
