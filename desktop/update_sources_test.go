package main

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
)

// owner 2026-12-08: raw GitHub kept serving an old version.json for an hour; the release's own copy is read too and
// the newest answer wins, and one address failing (an older release without the asset: 404) changes nothing
func TestLatestReleaseNewestWins(t *testing.T) {
	serve := func(v string) *httptest.Server {
		return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			fmt.Fprintf(w, `{"version":%q,"url":"https://example.invalid/%s.exe"}`, v, v)
		}))
	}
	fresh, stale := serve("2026.12.08.1556"), serve("2026.12.07.2328")
	defer fresh.Close()
	defer stale.Close()
	missing := httptest.NewServer(http.NotFoundHandler())
	defer missing.Close()
	for _, urls := range [][]string{{fresh.URL, stale.URL}, {stale.URL, fresh.URL}, {missing.URL, fresh.URL}} {
		r, err := latestReleaseFrom(urls)
		if err != nil || r.Version != "2026.12.08.1556" {
			t.Fatalf("%v: got %+v, %v", urls, r, err)
		}
	}
	if r, err := latestReleaseFrom([]string{missing.URL, stale.URL}); err != nil || r.Version != "2026.12.07.2328" {
		t.Fatalf("a missing release copy should fall back to the raw one: %+v, %v", r, err)
	}
	if _, err := latestReleaseFrom([]string{missing.URL}); err == nil {
		t.Fatal("no answer at all should be an error")
	}
	if u := updateURLs(); len(u) != 2 || u[0] != releaseVersionURL {
		t.Fatalf("the release's copy comes first: %v", u)
	}
}

// Sscan read "08" as octal and gave 0, so 2026.12.08.1556 looked older than 2026.12.07.2328 (owner 2026-12-08)
func TestNewerVersionLeadingZeros(t *testing.T) {
	cases := []struct {
		a, b string
		want bool
	}{
		{"2026.12.08.1556", "2026.12.07.2328", true}, {"2026.12.07.2328", "2026.12.08.1556", false},
		{"2026.12.09.0100", "2026.12.08.2359", true}, {"2026.12.08.0859", "2026.12.08.0858", true},
		{"2026.12.08.0858", "2026.12.08.0859", false}, {"2026.12.10.0001", "2026.12.09.2359", true},
		{"2026.12.08.1556", "2026.12.08.1556", false},
	}
	for _, c := range cases {
		if got := newerVersion(c.a, c.b); got != c.want {
			t.Errorf("newerVersion(%s, %s) = %v, want %v", c.a, c.b, got, c.want)
		}
	}
}
