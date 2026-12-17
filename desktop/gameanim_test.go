package main

import (
	"bytes"
	"encoding/binary"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// a made-up animation: ROOT turns and rises over three frames, the hip never changes
func fakeAnim() []byte {
	le := binary.LittleEndian
	b := make([]byte, 0x80)
	copy(b, []byte{0xCC, 0xCC, 0xCC, 0xCC})
	le.PutUint64(b[0x10:], animGUID)
	put := func(p int, data []byte, n int) { // a list: where it starts from here, how many, 1
		for len(b)%16 != 0 {
			b = append(b, 0)
		}
		le.PutUint64(b[p:], uint64(len(b)-p))
		le.PutUint32(b[p+8:], uint32(n))
		le.PutUint32(b[p+12:], 1)
		b = append(b, data...)
	}
	quat := func(x, y, z float64) []byte { // w left out
		var o bytes.Buffer
		for _, v := range []float64{x, y, z} {
			binary.Write(&o, le, uint16(math.Round(0x3FFF*(v*math.Sqrt2+1))))
		}
		return o.Bytes()
	}
	vec := func(x, y, z float32) []byte {
		var o bytes.Buffer
		binary.Write(&o, le, []float32{x, y, z, 1})
		return o.Bytes()
	}
	frame := func(p int, r, s, t []byte) {
		put(p, r, len(r)/2)
		put(p+0x10, s, len(s)/16)
		put(p+0x20, t, len(t)/16)
	}
	frame(0x20, quat(0.5, 0, 0), vec(1, 1, 1), vec(-0.1, 0.02, -0.12))
	put(0x50, make([]byte, 3*0x30), 3)
	at := len(b) - 3*0x30
	for i := 0; i < 3; i++ {
		frame(at+i*0x30, quat(0, math.Sin(float64(i)*0.1), 0), nil, vec(0, 1+float32(i)*0.25, 0))
	}
	put(0x60, make([]byte, 2*0x20), 2)
	na := len(b) - 2*0x20
	for i, n := range []string{"player01_ROOTSHJnt\x00", "player01_l_leg_HipSHJnt\x00"} {
		put(na+i*0x20, []byte(n), len(n))
		le.PutUint32(b[na+i*0x20+0x10:], uint32(i)) // rotation: 0 animated, 1 still
		le.PutUint32(b[na+i*0x20+0x14:], 0)         // scale: still
		le.PutUint32(b[na+i*0x20+0x18:], uint32(i))
	}
	le.PutUint32(b[0x70:], 3)
	le.PutUint32(b[0x74:], 2)
	return b
}

func TestParseAnim(t *testing.T) {
	raw := fakeAnim()
	c, err := parseAnim(raw, "test")
	if err != nil {
		t.Fatal(err)
	}
	root, hip := c.Joints["ROOT"], c.Joints["l_leg_Hip"]
	if c.FPS != 60 || c.Frames != 3 || root == nil || hip == nil || len(root.R) != 3 || len(root.T) != 3 || len(hip.R) != 1 || len(hip.T) != 1 {
		t.Fatalf("clip %+v root %+v hip %+v", c, root, hip)
	}
	if near := func(a, b float64) bool { return math.Abs(a-b) < 1e-4 }; !near(root.R[2][1], math.Sin(0.2)) || !near(root.R[2][3], math.Cos(0.2)) || root.T[2][1] != 1.5 || !near(hip.R[0][0], 0.5) || !near(hip.T[0][2], -0.12) {
		t.Errorf("root %v %v hip %v %v", root.R, root.T, hip.R, hip.T)
	}
	// anything cut short or changed is refused, never a crash
	for n := 0; n < len(raw); n += 7 {
		parseAnim(raw[:n], "cut")
	}
	for i := 0x20; i < len(raw); i++ {
		bad := append([]byte(nil), raw...)
		bad[i] ^= 0xFF
		parseAnim(bad, "bad")
	}
	for n, want := range map[string]bool{"emotes/0h_emote_laugh": true, "../playercharacter": false, "a//b": false, "/etc/passwd": false, "": false, "A": false} {
		if animNameRe.MatchString(n) != want {
			t.Errorf("name %q", n)
		}
	}
}

// HSE_TEST_ANIMS=<an unpacked "Traveller animations" zip> reads every real one.
func TestParseRealAnims(t *testing.T) {
	dir := os.Getenv("HSE_TEST_ANIMS")
	if dir == "" {
		t.Skip("HSE_TEST_ANIMS not set")
	}
	n := 0
	filepath.Walk(filepath.Join(dir, travellerAnims), func(p string, _ os.FileInfo, err error) error {
		if err != nil || !strings.HasSuffix(p, ".anim.mbin") {
			return nil
		}
		raw, _ := os.ReadFile(p)
		c, err := parseAnim(raw, filepath.Base(p))
		if err != nil {
			t.Error(err)
			return nil
		}
		for j, v := range c.Joints {
			for _, q := range v.R {
				if l := math.Sqrt(q[0]*q[0] + q[1]*q[1] + q[2]*q[2] + q[3]*q[3]); math.Abs(l-1) > 0.01 {
					t.Errorf("%s %s: turn of length %f", p, j, l)
					return nil
				}
			}
		}
		if c.Joints["ROOT"] == nil || c.Joints["l_leg_Hip"] == nil {
			t.Logf("%s has no body joints", p)
		}
		n++
		return nil
	})
	t.Logf("%d animations read", n)
	if n < 400 {
		t.Errorf("only %d", n)
	}
}
