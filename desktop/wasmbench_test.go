package main

import "testing"

func TestTextureSpeed(t *testing.T) {
	d := textureWork(12)
	t.Logf("native, one thread: 12 textures in %v (%v each)", d, d/12)
}
