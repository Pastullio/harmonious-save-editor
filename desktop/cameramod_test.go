package main

import (
	"bytes"
	"encoding/base64"
	"encoding/binary"
	"image"
	"image/png"
	"math"
	"testing"
)

// a GcCameraGlobals in libMBIN's layout with plausible numbers: angles in degrees, as the game's own files show them
func fakeCameraGlobals() []byte {
	b := make([]byte, camData+0x5200)
	binary.LittleEndian.PutUint32(b, 0xCCCCCCCC)
	binary.LittleEndian.PutUint64(b[0x10:], cameraGlobalsGUID)
	c := camFile{b}
	for _, p := range append(footCams(), shipCams...) {
		copy(b[camData+p:], "Cam")
		c.set(p+cfVertRotationMax, 60)
		c.set(p+cfVertRotationMin, -40)
		c.set(p+cfLookStickLimit, 60)
		c.set(p+cfOffsetX, 0.6)
		c.set(p+cfBackMinDistance, 2.5)
		c.set(p+cfBackMaxDistance, 3)
		c.set(p+cfUpMinDistance, 1)
		c.set(p+cfUpMaxDistance, 2)
		c.set(p+cfVelocityAnticipate, 0.4)
		c.set(p+cfHorizRotMaxFrame, 10)
		c.set(p+cfVertRotationSpeed, 2)
	}
	c.set(cgShipCamLookInterp, 8)
	c.set(cgBuildingModeMaxDistance, 60)
	c.set(cgPhotoModeMaxDistance, 150)
	c.set(cgPhotoModeMaxDistSpace, 150)
	c.set(cgPhotoModeMoveSpeed, 10)
	return b
}

func near(a, b float64) bool { return math.Abs(a-b) < 1e-3 }

func TestPatchCameraGlobals(t *testing.T) {
	src := fakeCameraGlobals()
	out, err := patchCameraGlobals(src, cameraChoice{Foot: true, Ship: true, Photo: true, Film: true, Follow: true})
	if err != nil {
		t.Fatal(err)
	}
	c := camFile{out}
	run, spaceship := 0x2570, 0x4110
	if !near(c.f(run+cfVertRotationMax), 85) || !near(c.f(run+cfVertRotationMin), -85) {
		t.Fatalf("on foot: %v %v", c.f(run+cfVertRotationMax), c.f(run+cfVertRotationMin))
	}
	if !near(c.f(spaceship+cfLookStickLimit), 180) || !near(c.f(spaceship+cfVertRotationMin), -85) {
		t.Fatalf("ship: %v", c.f(spaceship+cfLookStickLimit))
	}
	if !near(c.f(cgPhotoModeMaxDistance), 100000) || !near(c.f(cgPhotoModeMoveSpeed), 20) || !near(c.f(cgBuildingModeMaxDistance), 100000) {
		t.Fatal("photo / film")
	}
	if !near(c.f(run+cfOffsetX), 0) || !near(c.f(run+cfBackMaxDistance), 4.2) || !near(c.f(run+cfVelocityAnticipate), 0) {
		t.Fatal("follow")
	}
	if src[camData+run+cfVertRotationMax] == out[camData+run+cfVertRotationMax] && near(camFile{src}.f(run+cfVertRotationMax), 85) {
		t.Fatal("the source was changed")
	}
	// only what was chosen changes
	only, _ := patchCameraGlobals(src, cameraChoice{Photo: true})
	if !near(camFile{only}.f(run+cfVertRotationMax), 60) || !near(camFile{only}.f(cgBuildingModeMaxDistance), 60) {
		t.Fatal("photo alone changed other things")
	}
	// turning slower scales every third-person camera's turn speed and the ship's free look, nothing else
	slow, _ := patchCameraGlobals(src, cameraChoice{Turn: 0.6})
	if !near(camFile{slow}.f(spaceship+cfHorizRotMaxFrame), 6) || !near(camFile{slow}.f(run+cfVertRotationSpeed), 1.2) || !near(camFile{slow}.f(cgShipCamLookInterp), 4.8) || !near(camFile{slow}.f(run+cfVertRotationMax), 60) {
		t.Fatal("turn speed")
	}
	if !(cameraChoice{Turn: 0.6}).any() || (cameraChoice{Turn: 1}).any() {
		t.Fatal("turn alone should make a mod; 100% should not")
	}
	// ship and corvette distances, free look range
	far, _ := patchCameraGlobals(src, cameraChoice{Ship: true, Look: 150, ShipDist: 1.5, CorvDist: 2})
	fc := camFile{far}
	if !near(fc.f(spaceship+cfLookStickLimit), 150) || !near(fc.f(spaceship+cfBackMaxDistance), 4.5) || !near(fc.f(spaceship+cfUpMaxDistance), 3) {
		t.Fatalf("starship distance/look: %v %v", fc.f(spaceship+cfBackMaxDistance), fc.f(spaceship+cfLookStickLimit))
	}
	if !near(fc.f(corvetteCam+cfBackMinDistance), 5) || !near(fc.f(corvetteCam+cfUpMinDistance), 2) {
		t.Fatal("corvette distance")
	}
	if !near(fc.f(run+cfBackMaxDistance), 3) {
		t.Fatal("ship distance moved the on-foot camera")
	}
	if !(cameraChoice{CorvDist: 1.4}).any() || (cameraChoice{ShipDist: 1}).any() {
		t.Fatal("distance alone should make a mod; 100% should not")
	}
	big, _ := patchCameraGlobals(src, cameraChoice{ShipDist: 9, Ship: true, Look: 20})
	if !near(camFile{big}.f(spaceship+cfBackMaxDistance), 7.5) || !near(camFile{big}.f(spaceship+cfLookStickLimit), 90) {
		t.Fatal("limits")
	}
	// radians stay radians
	r := fakeCameraGlobals()
	camFile{r}.set(run+cfVertRotationMax, 1.0)
	ro, _ := patchCameraGlobals(r, cameraChoice{Foot: true})
	if !near(camFile{ro}.f(run+cfVertRotationMax), 85*math.Pi/180) {
		t.Fatalf("radians: %v", camFile{ro}.f(run+cfVertRotationMax))
	}
	// another layout, or numbers that aren't numbers, are refused
	bad := fakeCameraGlobals()
	binary.LittleEndian.PutUint64(bad[0x10:], 1)
	if _, err := patchCameraGlobals(bad, cameraChoice{Foot: true}); err == nil {
		t.Fatal("other template accepted")
	}
	bad = fakeCameraGlobals()
	camFile{bad}.set(cgPhotoModeMaxDistance, math.NaN())
	if _, err := patchCameraGlobals(bad, cameraChoice{Foot: true}); err == nil {
		t.Fatal("NaN accepted")
	}
}

func TestCameraModHud(t *testing.T) {
	ch := cameraChoice{Dot: "hide"}
	if !ch.any() || ch.camera() {
		t.Fatal("a hidden dot alone is a mod without camera settings")
	}
	f, err := ch.hudFiles()
	if err != nil || len(f) != 1 || len(f[hudDotFile]) != 128+16*16*4 {
		t.Fatalf("dot: %v %d", err, len(f[hudDotFile]))
	}
	for _, b := range f[hudDotFile][128:] {
		if b != 0 {
			t.Fatal("the hidden dot isn't see-through")
		}
	}
	// a ready-made or own picture goes in the aiming circle's place at 128 px
	img := image.NewNRGBA(image.Rect(0, 0, 40, 40))
	for i := range img.Pix {
		img.Pix[i] = 255
	}
	var buf bytes.Buffer
	png.Encode(&buf, img)
	pic := cameraChoice{Ring: "pic", RingPic: "data:image/png;base64," + base64.StdEncoding.EncodeToString(buf.Bytes())}
	f, err = pic.hudFiles()
	if err != nil || len(f[hudRingFile]) != 128+128*128*4 {
		t.Fatalf("ring: %v", err)
	}
	if (cameraChoice{Ring: "pic"}).any() {
		t.Fatal("pic without a picture made a mod")
	}
	if _, err := (cameraChoice{Ring: "pic", RingPic: "data:image/png;base64,AAAA"}).hudFiles(); err == nil {
		t.Fatal("a broken picture was accepted")
	}
}
