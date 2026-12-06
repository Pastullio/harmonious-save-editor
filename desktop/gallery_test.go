package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// Post to the gallery goes through the app: the code and picture reach the gallery marked from DryDock, and its answer
// (or its refusal, with the status) comes back with the gallery's address.
func TestGalleryPost(t *testing.T) {
	var got map[string]any
	gal := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/post" {
			w.WriteHeader(404)
			return
		}
		b, _ := io.ReadAll(r.Body)
		json.Unmarshal(b, &got)
		if strings.Contains(got["code"].(string), "BAD") {
			w.WriteHeader(400)
			io.WriteString(w, `{"error":"This code is cut off or damaged."}`)
			return
		}
		io.WriteString(w, `{"id":"0123456789ab","key":"k","picture":"waiting"}`)
	}))
	defer gal.Close()
	t.Setenv("HSE_GALLERY_URL", gal.URL+"/")
	post := func(body string) (*httptest.ResponseRecorder, map[string]any) {
		rec := httptest.NewRecorder()
		handleGalleryPost(rec, httptest.NewRequest("POST", "/api/gallery/post", strings.NewReader(body)))
		ans := map[string]any{}
		json.Unmarshal(rec.Body.Bytes(), &ans)
		return rec, ans
	}
	rec, ans := post(`{"code":"HDT1:abcdefgh","picture":"data:image/webp;base64,AAAA","ok":true}`)
	if rec.Code != 200 || ans["id"] != "0123456789ab" || ans["site"] != gal.URL {
		t.Fatalf("posted: %d %v", rec.Code, ans)
	}
	if got["from"] != "drydock" || got["ok"] != true || got["picture"] != "data:image/webp;base64,AAAA" {
		t.Fatalf("the gallery got %v", got)
	}
	rec, ans = post(`{"code":"HDT1:BADBADBAD"}`)
	if rec.Code != 400 || !strings.Contains(ans["error"].(string), "damaged") {
		t.Fatalf("refusal: %d %v", rec.Code, ans)
	}
	if rec, _ := post(`{"code":"hello"}`); rec.Code != 400 {
		t.Fatalf("not a code: %d", rec.Code)
	}
	t.Setenv("HSE_GALLERY_URL", "http://127.0.0.1:1")
	if rec, _ := post(`{"code":"HDT1:abcdefgh"}`); rec.Code != 502 {
		t.Fatalf("gallery down: %d", rec.Code)
	}
}
