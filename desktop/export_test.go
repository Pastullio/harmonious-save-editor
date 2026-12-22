package main

import "testing"

// Every kind of file the page hands to /api/export must be allowed (2026-12-22: the corvette
// file for the developer is a .zip and was refused with "not an export file name").
func TestExportExtensions(t *testing.T) {
	for _, e := range []string{".json", ".nmsship", ".so", ".png", ".txt", ".glb", ".py", ".zip"} {
		if !exportExts[e] {
			t.Errorf("%s is not allowed in Exports", e)
		}
	}
}
