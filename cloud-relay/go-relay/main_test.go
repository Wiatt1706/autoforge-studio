package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestMobileStreamRouting(t *testing.T) {
	// No registered PC. HTTP must still answer the preflight and expose
	// offline errors to the browser; only WebSocket upgrades take the WS path.
	hub := &Hub{}
	for _, tt := range []struct {
		method  string
		suffix  string
		upgrade bool
		status  int
		cors    string
	}{
		{http.MethodOptions, "", false, http.StatusNoContent, "*"},
		{http.MethodPost, "", false, http.StatusServiceUnavailable, "*"},
		{http.MethodPost, "/start", false, http.StatusServiceUnavailable, "*"},
		{http.MethodGet, "", true, http.StatusServiceUnavailable, ""},
	} {
		req := httptest.NewRequest(tt.method, "/d/pc_test/api/remote/stream"+tt.suffix, nil)
		req.Header.Set("Origin", "https://mobile.example")
		if tt.upgrade {
			req.Header.Set("Connection", "Upgrade")
			req.Header.Set("Upgrade", "websocket")
		}
		res := httptest.NewRecorder()
		hub.ServeHTTP(res, req)
		if res.Code != tt.status || res.Header().Get("Access-Control-Allow-Origin") != tt.cors {
			t.Errorf("%s %s: status %d, headers %v", tt.method, req.URL.Path, res.Code, res.Header())
		}
	}
}
