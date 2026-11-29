// Controlled local delivery fixture. All response identities are build inputs.
package main

import (
	"encoding/json"
	"net/http"
	"os"
	"time"
)

var release = "unset"
var sourceSHA = "unset"
var ready = "true"

func main() {
	mux := http.NewServeMux()
	mux.HandleFunc("/health/live", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("live\n"))
	})
	mux.HandleFunc("/health/ready", func(w http.ResponseWriter, r *http.Request) {
		if ready != "true" {
			w.WriteHeader(http.StatusServiceUnavailable)
			_, _ = w.Write([]byte("controlled readiness failure\n"))
			return
		}
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("ready\n"))
	})
	mux.HandleFunc("/version", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		_ = json.NewEncoder(w).Encode(map[string]string{
			"release": release, "source_sha256": sourceSHA, "pod": os.Getenv("HOSTNAME"),
		})
	})
	server := &http.Server{Addr: ":8080", Handler: mux, ReadHeaderTimeout: 2 * time.Second,
		ReadTimeout: 3 * time.Second, WriteTimeout: 3 * time.Second, IdleTimeout: 5 * time.Second,
		MaxHeaderBytes: 8192}
	if err := server.ListenAndServe(); err != nil {
		panic(err)
	}
}
