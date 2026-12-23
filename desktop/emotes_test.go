package main

import (
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestDequatIdentity(t *testing.T) {
	// w dropped (index 0 counted from w backwards): every stored value at 0 -> 0x3FFF
	q := dequat(0x3FFF, 0x3FFF, 0x3FFF)
	if math.Abs(float64(q[3])-1) > 1e-4 || q[0] != 0 || q[1] != 0 || q[2] != 0 {
		t.Fatalf("identity: %v", q)
	}
	// x dropped (index 3): top bits 1,1
	q = dequat(0x3FFF|0x8000, 0x3FFF|0x8000, 0x3FFF)
	if math.Abs(float64(q[0])-1) > 1e-4 {
		t.Fatalf("x dropped: %v", q)
	}
}

func TestEmoteIDStable(t *testing.T) {
	a, b := emoteID("0h_sit_happy_01"), emoteID("0H_SIT_HAPPY_01")
	if a != b || len(a) != 15 || !strings.HasPrefix(a, "HDD_") {
		t.Fatalf("%q %q", a, b)
	}
}

func TestLocTable(t *testing.T) {
	x := string(locTableXML(map[string]string{"HDD_1_N": `Sit "chill" & wave`}))
	if !strings.Contains(x, `value="Sit &#34;chill&#34; &amp; wave"`) || !strings.Contains(x, "cTkLocalisationTable") {
		t.Fatal(x)
	}
}

// HSE_TEST_EMOTES=<the emote developer zip unpacked> reads the owner's real files
func TestEmotesReal(t *testing.T) {
	dir := os.Getenv("HSE_TEST_EMOTES")
	if dir == "" {
		t.Skip("HSE_TEST_EMOTES not set")
	}
	rd := func(p string) []byte {
		b, err := os.ReadFile(filepath.Join(dir, filepath.FromSlash(p)))
		if err != nil {
			t.Fatal(err)
		}
		return b
	}
	list, err := parseAnimComponent(rd(animComponentFile))
	if err != nil {
		t.Fatal(err)
	}
	if len(list) != 537 || list[0].Name != "0H_IDLE" {
		t.Fatalf("%d anims, first %v", len(list), list[0])
	}
	anims := map[string]bool{}
	for _, a := range list {
		anims[strings.ToUpper(a.Name)] = true
		if _, err := parseAnimClip(rd(a.File)); err != nil {
			t.Fatalf("%s: %v", a.Name, err)
		}
	}
	c, _ := parseAnimClip(rd("models/common/player/playercharacter/anims/emotes/0h_emote_greet_wave.anim.mbin"))
	if c.Frames != 151 || len(c.Nodes) != 300 || c.Nodes[1].N != "ROOT" {
		t.Fatalf("wave: %d frames %d nodes %q", c.Frames, len(c.Nodes), c.Nodes[1].N)
	}
	em, err := parseEmoteMenu(rd(emoteMenuFile))
	if err != nil || em.count != 32 {
		t.Fatalf("menu: %v %v", em, err)
	}
	// unchanged when nothing is added: the same bytes back
	same, _, err := buildEmoteMenu(em, nil, anims, nil)
	if err != nil || string(same) != string(em.raw) {
		t.Fatalf("rebuild of the stock list differs (%v): %d vs %d bytes", err, len(same), len(em.raw))
	}
	out, ids, err := buildEmoteMenu(em, []emotePick{{Anim: "0H_SIT_HAPPY_01", Loop: true}, {Anim: "EMOTE_HONK_HORN"}, {Anim: "0h_chatter_01"}}, anims, map[string]string{emoteID("0H_CHATTER_01"): "TEXTURES/UI/X.DDS"})
	if err != nil || len(ids) != 3 {
		t.Fatal(err, ids)
	}
	em2, err := parseEmoteMenu(out)
	if err != nil || em2.count != 35 {
		t.Fatalf("%v %v", em2, err)
	}
	st := em2.stock()
	if st[0].ID != "EMOTE_WAVE" || st[32].Anim != "0H_SIT_HAPPY_01" || st[32].ID != ids[0] || st[32].Title != ids[0]+"_N" {
		t.Fatalf("%+v", st[32])
	}
	m := &mbin{out}
	e := em2.entries + 34*emoteEntrySize
	if m.vstr(e+0x110) != "TEXTURES/UI/X.DDS" || m.vstr(em2.entries+0x110) != "TEXTURES/UI/FRONTEND/ICONS/QUICKMENU/EMOTES/WAVE.DDS" {
		t.Fatalf("icons %q %q", m.vstr(e+0x110), m.vstr(em2.entries+0x110))
	}
	if m.fstr(em2.entries+32*emoteEntrySize+0x190, 0x10) != "0H_SIT_HAPPY_01" || m.fstr(e+0x190, 0x10) != "" {
		t.Fatal("loop field")
	}
	if _, _, err := buildEmoteMenu(em, []emotePick{{Anim: "NOT_AN_ANIM"}}, anims, nil); err == nil {
		t.Fatal("an unknown animation was taken")
	}
}
