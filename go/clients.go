package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	gofeatureflag "github.com/open-feature/go-sdk-contrib/providers/go-feature-flag/pkg"
	"github.com/open-feature/go-sdk-contrib/providers/ofrep"
	"github.com/open-feature/go-sdk/openfeature"
)

const (
	kindOFREP     = "ofrep"
	kindGOFF      = "goff"
	kindInProcess = "goff-inprocess"

	cacheDisabled = "disabled"
	readyTimeout  = 30 * time.Second
	maxWait       = time.Minute
)

type options struct {
	PollIntervalMs        *int64  `json:"pollIntervalMs"`
	Cache                 *string `json:"cache"`
	TimeoutMs             *int64  `json:"timeoutMs"`
	DisableDataCollection *bool   `json:"disableDataCollection"`
	DataFlushIntervalMs   *int64  `json:"dataFlushIntervalMs"`
}

type clientConfig struct {
	Kind     string  `json:"kind"`
	RelayURL string  `json:"relayUrl"`
	APIKey   string  `json:"apiKey"`
	Options  options `json:"options"`
}

type evaluation struct {
	FlagKey string          `json:"flagKey"`
	Type    string          `json:"type"`
	Default json.RawMessage `json:"default"`
	Context map[string]any  `json:"context"`
}

type details struct {
	Value        any            `json:"value"`
	Variant      string         `json:"variant,omitempty"`
	Reason       string         `json:"reason,omitempty"`
	ErrorCode    string         `json:"errorCode,omitempty"`
	ErrorMessage string         `json:"errorMessage,omitempty"`
	FlagMetadata map[string]any `json:"flagMetadata,omitempty"`
}

type event struct {
	N            int      `json:"n"`
	Type         string   `json:"type"`
	FlagsChanged []string `json:"flagsChanged,omitempty"`
	Message      string   `json:"message,omitempty"`
	ErrorCode    string   `json:"errorCode,omitempty"`
}

type library struct {
	SDK     string `json:"sdk"`
	Version string `json:"version"`
}

type provider struct {
	Kind        string  `json:"kind"`
	SDK         string  `json:"sdk"`
	Version     string  `json:"version"`
	OpenFeature library `json:"openfeature"`
}

type trackingDetails struct {
	Value      *json.Number   `json:"value"`
	Attributes map[string]any `json:"attributes"`
}

type tracking struct {
	Name    string           `json:"name"`
	Context map[string]any   `json:"context"`
	Details *trackingDetails `json:"details"`
}

type health struct {
	Driver    string     `json:"driver"`
	Providers []provider `json:"providers"`
}

// instance is one SDK client with the events it has seen.
type instance struct {
	kind   string
	domain string
	client *openfeature.Client

	mu     sync.Mutex
	events []event
	// changed is closed and replaced at every new event.
	changed chan struct{}
}

func (i *instance) record(kind string) openfeature.EventCallback {
	callback := func(d openfeature.EventDetails) {
		i.mu.Lock()
		defer i.mu.Unlock()

		i.events = append(i.events, event{
			N: len(i.events) + 1, Type: kind, FlagsChanged: d.FlagChanges,
			Message: d.Message, ErrorCode: string(d.ErrorCode),
		})
		close(i.changed)
		i.changed = make(chan struct{})
	}

	return &callback
}

// since returns the events after n, and the channel that closes at the next one.
func (i *instance) since(n int) ([]event, int, <-chan struct{}) {
	i.mu.Lock()
	defer i.mu.Unlock()

	return append([]event{}, i.events[min(n, len(i.events)):]...), len(i.events), i.changed
}

type driver struct {
	mu      sync.Mutex
	clients map[string]*instance
	domains atomic.Int64
}

func newDriver() *driver { return &driver{clients: map[string]*instance{}} }

func moduleVersion(path string) string {
	info, ok := debug.ReadBuildInfo()
	if !ok {
		return ""
	}

	i := slices.IndexFunc(info.Deps, func(m *debug.Module) bool { return m.Path == path })
	if i < 0 {
		return ""
	}

	return strings.TrimPrefix(info.Deps[i].Version, "v")
}

func providers() health {
	const contrib = "github.com/open-feature/go-sdk-contrib/providers/"

	const sdk = "github.com/open-feature/go-sdk"

	of := library{SDK: sdk, Version: moduleVersion(sdk)}
	entry := func(kind, module string) provider {
		return provider{Kind: kind, SDK: module, Version: moduleVersion(module), OpenFeature: of}
	}

	return health{Driver: "go", Providers: []provider{
		entry(kindOFREP, contrib+"ofrep"),
		entry(kindGOFF, contrib+"go-feature-flag"),
		entry(kindInProcess, contrib+"go-feature-flag"),
	}}
}

func milliseconds(v *int64) time.Duration {
	if v == nil {
		return 0
	}

	return time.Duration(*v) * time.Millisecond
}

func newProvider(c clientConfig) (openfeature.FeatureProvider, error) {
	o := c.Options

	switch c.Kind {
	case kindOFREP:
		if o.PollIntervalMs != nil || o.Cache != nil || o.DisableDataCollection != nil || o.DataFlushIntervalMs != nil {
			return nil, badRequest("kind ofrep has the option timeoutMs only")
		}

		var opts []ofrep.Option
		if c.APIKey != "" {
			opts = append(opts, ofrep.WithBearerToken(c.APIKey))
		}

		if o.TimeoutMs != nil {
			opts = append(opts, ofrep.WithTimeout(milliseconds(o.TimeoutMs)))
		}

		return ofrep.NewProvider(c.RelayURL, opts...), nil
	case kindGOFF, kindInProcess:
		po := gofeatureflag.ProviderOptions{
			Endpoint: c.RelayURL, APIKey: c.APIKey, EvaluationType: gofeatureflag.EvaluationTypeRemote,
			DataCollectorDisabled:        o.DisableDataCollection != nil && *o.DisableDataCollection,
			DataCollectorCollectInterval: milliseconds(o.DataFlushIntervalMs),
			FlagChangePollingInterval:    milliseconds(o.PollIntervalMs),
		}
		if o.TimeoutMs != nil {
			po.HTTPClient = &http.Client{Timeout: milliseconds(o.TimeoutMs)}
		}

		if c.Kind == kindInProcess {
			if o.Cache != nil {
				return nil, badRequest("kind goff-inprocess has no option cache")
			}

			po.EvaluationType = gofeatureflag.EvaluationTypeInProcess
		} else {
			if o.PollIntervalMs != nil {
				return nil, badRequest("kind goff has no option pollIntervalMs")
			}

			if o.Cache != nil && *o.Cache != cacheDisabled {
				return nil, badRequest("cache can only be %q", cacheDisabled)
			}

			po.DisableCache = o.Cache != nil
		}

		return gofeatureflag.NewProvider(po)
	default:
		return nil, badRequest("unknown kind %q", c.Kind)
	}
}

func sdkError(err error) error {
	code := openfeature.GeneralCode

	var init *openfeature.ProviderInitError
	if errors.As(err, &init) {
		code = init.ErrorCode
	}

	return &apiError{
		status: http.StatusUnprocessableEntity, Code: string(code), Message: err.Error(),
		Class: fmt.Sprintf("%T", err),
	}
}

func (d *driver) create(ctx context.Context, id string, c clientConfig) error {
	if c.RelayURL == "" {
		return badRequest("relayUrl is required")
	}

	p, err := newProvider(c)
	if err != nil {
		var known *apiError
		if errors.As(err, &known) {
			return err
		}

		return sdkError(err)
	}

	d.remove(id)

	i := &instance{kind: c.Kind, domain: id + "#" + strconv.FormatInt(d.domains.Add(1), 10), changed: make(chan struct{})}

	ctx, cancel := context.WithTimeout(ctx, readyTimeout)
	defer cancel()

	if err := openfeature.SetNamedProviderWithContextAndWait(ctx, i.domain, p); err != nil {
		release(i.domain)

		return sdkError(err)
	}

	i.client = openfeature.NewClient(i.domain)
	for kind, name := range map[openfeature.EventType]string{
		openfeature.ProviderReady:        "ready",
		openfeature.ProviderConfigChange: "configurationChanged",
		openfeature.ProviderError:        "error",
		openfeature.ProviderStale:        "stale",
	} {
		i.client.AddHandler(kind, i.record(name))
	}

	d.mu.Lock()
	defer d.mu.Unlock()
	d.clients[id] = i

	return nil
}

// release binds another provider to the domain, so the SDK shuts the old one down.
func release(domain string) {
	_ = openfeature.SetNamedProvider(domain, openfeature.NoopProvider{})
}

func (d *driver) remove(id string) bool {
	d.mu.Lock()
	i, ok := d.clients[id]
	delete(d.clients, id)
	d.mu.Unlock()

	if ok {
		release(i.domain)
	}

	return ok
}

func (d *driver) find(id string) (*instance, error) {
	d.mu.Lock()
	defer d.mu.Unlock()

	i, ok := d.clients[id]
	if !ok {
		return nil, &apiError{status: http.StatusNotFound, Code: "NOT_FOUND", Message: "no client " + id}
	}

	return i, nil
}

// plain turns the json.Numbers of a context into int64 or uint64 where they are whole, float64 otherwise. A number
// that none of them holds is refused rather than rounded.
func plain(v any) (any, error) {
	switch value := v.(type) {
	case json.Number:
		return number(value)
	case map[string]any:
		for k, item := range value {
			converted, err := plain(item)
			if err != nil {
				return nil, err
			}

			value[k] = converted
		}
	case []any:
		for k, item := range value {
			converted, err := plain(item)
			if err != nil {
				return nil, err
			}

			value[k] = converted
		}
	}

	return v, nil
}

func number(value json.Number) (any, error) {
	if !strings.ContainsAny(value.String(), ".eE") {
		if n, err := value.Int64(); err == nil {
			return n, nil
		}

		if n, err := strconv.ParseUint(value.String(), 10, 64); err == nil {
			return n, nil
		}
	} else if f, err := value.Float64(); err == nil {
		return f, nil
	}

	return nil, badRequest("the SDK cannot take the number %s without changing it", value)
}

// evaluationContext is the context as the caller sent it: only a non-empty string can be the targeting key of the
// SDK, so any other targetingKey stays an attribute of the same name and type.
func evaluationContext(sent map[string]any) (openfeature.EvaluationContext, error) {
	if _, err := plain(sent); err != nil {
		return openfeature.EvaluationContext{}, err
	}

	if key, ok := sent["targetingKey"].(string); ok && key != "" {
		delete(sent, "targetingKey")

		return openfeature.NewEvaluationContext(key, sent), nil
	}

	return openfeature.NewTargetlessEvaluationContext(sent), nil
}

// track calls the tracking API of the SDK.
func (i *instance) track(ctx context.Context, t tracking) error {
	if t.Name == "" {
		return badRequest("name is required")
	}

	attrs, err := evaluationContext(t.Context)
	if err != nil {
		return err
	}

	var value float64

	var attributes map[string]any

	if t.Details != nil {
		if t.Details.Value != nil {
			if value, err = t.Details.Value.Float64(); err != nil {
				return badRequest("details.value: %v", err)
			}
		}

		if _, err := plain(t.Details.Attributes); err != nil {
			return err
		}

		attributes = t.Details.Attributes
	}

	details := openfeature.NewTrackingEventDetails(value)
	for name, item := range attributes {
		details = details.Add(name, item)
	}

	i.client.Track(ctx, t.Name, attrs, details)

	return nil
}

func toDetails[T any](d openfeature.GenericEvaluationDetails[T]) details {
	return details{
		Value: d.Value, Variant: d.Variant, Reason: string(d.Reason), ErrorCode: string(d.ErrorCode),
		ErrorMessage: d.ErrorMessage, FlagMetadata: d.FlagMetadata,
	}
}

func typed[T any](
	ctx context.Context, e evaluation, attrs openfeature.EvaluationContext,
	call func(context.Context, string, T, openfeature.EvaluationContext, ...openfeature.Option) (
		openfeature.GenericEvaluationDetails[T], error),
) (details, error) {
	var def T
	if err := json.Unmarshal(e.Default, &def); err != nil {
		return details{}, badRequest("default is not a %s: %v", e.Type, err)
	}

	// an evaluation error is part of the details
	d, _ := call(ctx, e.FlagKey, def, attrs)

	return toDetails(d), nil
}

func (i *instance) evaluate(ctx context.Context, e evaluation) (details, error) {
	if e.FlagKey == "" || len(e.Default) == 0 {
		return details{}, badRequest("flagKey and default are required")
	}

	attrs, err := evaluationContext(e.Context)
	if err != nil {
		return details{}, err
	}

	switch e.Type {
	case "boolean":
		return typed(ctx, e, attrs, i.client.BooleanValueDetails)
	case "string":
		return typed(ctx, e, attrs, i.client.StringValueDetails)
	case "integer":
		return typed(ctx, e, attrs, i.client.IntValueDetails)
	case "float":
		return typed(ctx, e, attrs, i.client.FloatValueDetails)
	case "object":
		var def any
		if err := json.Unmarshal(e.Default, &def); err != nil {
			return details{}, badRequest("default: %v", err)
		}

		d, _ := i.client.ObjectValueDetails(ctx, e.FlagKey, def, attrs)

		return details{
			Value: d.Value, Variant: d.Variant, Reason: string(d.Reason), ErrorCode: string(d.ErrorCode),
			ErrorMessage: d.ErrorMessage, FlagMetadata: d.FlagMetadata,
		}, nil
	default:
		return details{}, badRequest("unknown type %q", e.Type)
	}
}

type eventsAnswer struct {
	Events []event `json:"events"`
	Last   int     `json:"last"`
}

func (i *instance) wait(r *http.Request) (eventsAnswer, error) {
	number := func(name string) (int, error) {
		raw := r.URL.Query().Get(name)
		if raw == "" {
			return 0, nil
		}

		n, err := strconv.Atoi(raw)
		if err != nil || n < 0 {
			return 0, badRequest("%s must be a number >= 0", name)
		}

		return n, nil
	}

	after, err := number("after")
	if err != nil {
		return eventsAnswer{}, err
	}

	waitMs, err := number("waitMs")
	if err != nil {
		return eventsAnswer{}, err
	}

	timeout := time.NewTimer(min(time.Duration(waitMs)*time.Millisecond, maxWait))
	defer timeout.Stop()

	for {
		events, last, changed := i.since(after)
		if len(events) > 0 {
			return eventsAnswer{Events: events, Last: last}, nil
		}

		select {
		case <-changed:
		case <-timeout.C:
			return eventsAnswer{Events: events, Last: last}, nil
		case <-r.Context().Done():
			return eventsAnswer{Events: events, Last: last}, nil
		}
	}
}

func (d *driver) handler() http.Handler {
	mux := http.NewServeMux()
	known := providers()

	mux.HandleFunc("GET /v1/health", func(w http.ResponseWriter, _ *http.Request) {
		reply(w, http.StatusOK, known, nil)
	})
	mux.HandleFunc("PUT /v1/clients/{id}", func(w http.ResponseWriter, r *http.Request) {
		id := r.PathValue("id")

		var c clientConfig

		err := decode(r, &c)
		if err == nil {
			err = d.create(r.Context(), id, c)
		}

		reply(w, http.StatusOK, map[string]any{"id": id, "ready": true}, err)
	})
	mux.HandleFunc("DELETE /v1/clients/{id}", func(w http.ResponseWriter, r *http.Request) {
		var err error
		if !d.remove(r.PathValue("id")) {
			_, err = d.find(r.PathValue("id"))
		}

		reply(w, http.StatusNoContent, nil, err)
	})
	mux.HandleFunc("POST /v1/clients/{id}/evaluate", func(w http.ResponseWriter, r *http.Request) {
		var (
			e   evaluation
			got details
		)

		i, err := d.find(r.PathValue("id"))
		if err == nil {
			err = decode(r, &e)
		}

		if err == nil {
			got, err = i.evaluate(r.Context(), e)
		}

		reply(w, http.StatusOK, got, err)
	})
	mux.HandleFunc("POST /v1/clients/{id}/track", func(w http.ResponseWriter, r *http.Request) {
		var t tracking

		i, err := d.find(r.PathValue("id"))
		if err == nil && i.kind == kindOFREP {
			err = &apiError{
				status: http.StatusNotImplemented, Code: "NOT_SUPPORTED",
				Message: "kind " + i.kind + " does not support tracking",
			}
		}

		if err == nil {
			err = decode(r, &t)
		}

		if err == nil {
			err = i.track(r.Context(), t)
		}

		reply(w, http.StatusOK, map[string]any{}, err)
	})
	mux.HandleFunc("PUT /v1/clients/{id}/context", func(w http.ResponseWriter, r *http.Request) {
		_, err := d.find(r.PathValue("id"))
		if err == nil {
			err = badRequest("only a web SDK has a static context")
		}

		reply(w, http.StatusOK, nil, err)
	})
	mux.HandleFunc("GET /v1/clients/{id}/events", func(w http.ResponseWriter, r *http.Request) {
		var got eventsAnswer

		i, err := d.find(r.PathValue("id"))
		if err == nil {
			got, err = i.wait(r)
		}

		reply(w, http.StatusOK, got, err)
	})

	return mux
}
