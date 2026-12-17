package main

import (
	"archive/zip"
	"bytes"
	"encoding/binary"
	"io"
	"math/rand"
	"strings"
	"testing"
)

// The zip of the traveller's animations: skeleton and entity first, then the moves Animate needs, never too big, and
// every animation it leaves out is named.
func TestAnimZip(t *testing.T) {
	noise := func(n int) []byte {
		b := make([]byte, n)
		rand.New(rand.NewSource(1)).Read(b)
		binary.LittleEndian.PutUint64(b[0x10:], 0xA2744D2D181CDEC5)
		binary.LittleEndian.PutUint32(b[0x70:], 31)
		binary.LittleEndian.PutUint32(b[0x74:], 62)
		b[0x78] = 1
		return b
	}
	p := "models/common/player/playercharacter/"
	files := map[string][]byte{
		p + "playercharacter.scene.mbin": noise(5000), p + "playercharacter.geometry.mbin.pc": noise(5000), p + "playercharacter.geometry.data.mbin.pc": noise(5000),
		p + "playercharacter/entities/playercharacter.entity.mbin": noise(3000),
		p + "anims/aaa.anim.mbin":                                  noise(60000), p + "anims/zwalk_f.anim.mbin": noise(50000),
		"models/planets/creatures/cow/walk.anim.mbin": noise(400), "textures/a.dds": noise(400),
	}
	var all []string
	for n := range files {
		all = append(all, n)
	}
	b, kept, left := animZip(all, func(n string) ([]byte, error) { return files[n], nil }, map[string][]byte{"traveller.glb": []byte("glTF")}, 100000)
	z, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		t.Fatal(err)
	}
	got := map[string]string{}
	for _, f := range z.File {
		r, _ := f.Open()
		d, err := io.ReadAll(r)
		if err != nil {
			t.Fatal(err)
		}
		got[f.Name] = string(d)
	}
	for _, n := range []string{"playercharacter.scene.mbin", "playercharacter.geometry.mbin.pc", "playercharacter/entities/playercharacter.entity.mbin", "anims/zwalk_f.anim.mbin"} {
		if got[p+n] != string(files[p+n]) {
			t.Errorf("%s is missing or changed", n)
		}
	}
	if kept != 4 || left != 1 || len(got) != 6 || len(b) > 100000 {
		t.Errorf("kept %d, left %d, %d in the zip, %d bytes", kept, left, len(got), len(b))
	}
	about := got["about.txt"]
	for _, s := range []string{"LEFT OUT (the zip would be too big) " + p + "anims/aaa.anim.mbin", "zwalk_f.anim.mbin: layout A2744D2D181CDEC5, 31 frames, 62 joints, 30 a second", "models/planets/creatures/cow/walk.anim.mbin"} {
		if !strings.Contains(about, s) {
			t.Errorf("about.txt doesn't say %q", s)
		}
	}
}
