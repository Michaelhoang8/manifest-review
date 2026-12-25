// One small program that plays both parts. As "ride" it's an escalator: a rider asks for the top floor and gets there
// a moment later. As "crowd" it's the shoppers: a steady stream of them, whether or not anything is running.
package main

import (
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

func ms(name string) time.Duration {
	n, _ := strconv.Atoi(os.Getenv(name))
	return time.Duration(n) * time.Millisecond
}

func ride() {
	name, version, broken := os.Getenv("HOSTNAME"), os.Getenv("VERSION"), os.Getenv("BROKEN") == "yes"
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)
	// Starting up takes a while, and nobody can get on yet.
	select {
	case <-time.After(ms("WARM_UP_MS")):
	case <-stop:
		return
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/ready", func(w http.ResponseWriter, r *http.Request) {
		if broken {
			http.Error(w, "stuck", http.StatusServiceUnavailable)
		}
	})
	mux.HandleFunc("/up", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Escalator", name)
		if broken {
			http.Error(w, "stuck", http.StatusInternalServerError)
			return
		}
		time.Sleep(ms("RIDE_MS"))
		fmt.Fprintf(w, "%s %s", version, name)
	})
	server := &http.Server{Addr: ":8080", Handler: mux}
	go func() {
		if err := server.ListenAndServe(); err != http.ErrServerClosed {
			panic(err)
		}
	}()
	<-stop
	if os.Getenv("LET_RIDERS_FINISH") == "yes" {
		ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
		defer cancel()
		_ = server.Shutdown(ctx)
	}
}

func crowd() {
	// Every rider makes a new connection, so each one is sent to whichever escalator is open right now.
	client := &http.Client{Timeout: 6 * time.Second, Transport: &http.Transport{DisableKeepAlives: true,
		DialContext: (&net.Dialer{Timeout: 2 * time.Second}).DialContext}}
	var wait sync.WaitGroup
	var lock sync.Mutex
	every, until := ms("EVERY_MS"), time.Now().Add(ms("FOR_MS"))
	tick := time.NewTicker(every)
	for i := 0; time.Now().Before(until); i++ {
		<-tick.C
		wait.Add(1)
		go func(i int) {
			defer wait.Done()
			start := time.Now()
			result, who := "", "-"
			reply, err := client.Get(os.Getenv("TARGET") + "/up")
			if err != nil {
				result = "cut"
				if strings.Contains(err.Error(), "dial") {
					result = "closed"
				}
			} else {
				who = reply.Header.Get("X-Escalator")
				_, err = io.Copy(io.Discard, reply.Body)
				reply.Body.Close()
				switch {
				case err != nil:
					result = "cut"
				case reply.StatusCode == 200:
					result = "up"
				default:
					result = "stuck"
				}
			}
			lock.Lock()
			fmt.Println("RIDER", i, start.UnixMilli(), time.Since(start).Milliseconds(), result, who)
			lock.Unlock()
		}(i)
	}
	wait.Wait()
	fmt.Println("DONE")
}

func main() {
	if os.Getenv("PART") == "crowd" {
		crowd()
	} else {
		ride()
	}
}
