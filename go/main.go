// Command driver is the driver of the Go providers: the contract of docs/driver.md. It asserts nothing.
package main

import (
	"bytes"
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"
)

func main() {
	addr := ":" + cmp.Or(os.Getenv("PORT"), "8080")

	if len(os.Args) > 1 && os.Args[1] == "healthcheck" {
		if err := healthcheck("http://127.0.0.1" + addr + "/v1/health"); err != nil {
			log.Fatal(err)
		}

		return
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	server := &http.Server{Addr: addr, Handler: newDriver().handler(), ReadHeaderTimeout: 10 * time.Second}

	go func() {
		<-ctx.Done()
		_ = server.Close()
	}()

	if err := server.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
		log.Print(err)
		stop()
		os.Exit(1)
	}
}

func healthcheck(url string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return err
	}

	res, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()

	if res.StatusCode != http.StatusOK {
		return fmt.Errorf("health: status %d", res.StatusCode)
	}

	return nil
}

// apiError is an error answer of the contract.
type apiError struct {
	status  int
	Code    string `json:"code"`
	Message string `json:"message"`
	Class   string `json:"class,omitempty"`
}

func (e *apiError) Error() string { return e.Message }

func badRequest(format string, args ...any) error {
	return &apiError{status: http.StatusBadRequest, Code: "BAD_REQUEST", Message: fmt.Sprintf(format, args...)}
}

// decode reads a body into a typed request, refusing unknown fields. Numbers stay json.Number.
func decode(r *http.Request, into any) error {
	var buf bytes.Buffer
	if _, err := buf.ReadFrom(http.MaxBytesReader(nil, r.Body, 1<<20)); err != nil {
		return badRequest("reading the body: %v", err)
	}

	if !json.Valid(buf.Bytes()) {
		return badRequest("the body is not JSON")
	}

	dec := json.NewDecoder(&buf)
	dec.DisallowUnknownFields()
	dec.UseNumber()

	if err := dec.Decode(into); err != nil {
		return badRequest("the body: %v", err)
	}

	return nil
}

func reply(w http.ResponseWriter, status int, body any, err error) {
	if err != nil {
		var known *apiError
		if !errors.As(err, &known) {
			known = &apiError{status: http.StatusInternalServerError, Code: "INTERNAL", Message: err.Error()}
		}

		status, body = known.status, map[string]*apiError{"error": known}
	}

	if body == nil {
		w.WriteHeader(status)

		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}
