// Package metrics holds the service's Prometheus metrics on a private registry (no global state).
package metrics

import (
	"net/http"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/collectors"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

// Metrics is every series the service exports.
type Metrics struct {
	Registry *prometheus.Registry

	Frames          *prometheus.CounterVec
	FramesShed      *prometheus.CounterVec
	FramesDuplicate *prometheus.CounterVec
	FramesFuture    *prometheus.CounterVec
	FramesUnscored  *prometheus.CounterVec
	Lag             *prometheus.GaugeVec
	Score           *prometheus.GaugeVec
	OpenIncidents   *prometheus.GaugeVec
	Events          *prometheus.CounterVec
	Suppressed      *prometheus.CounterVec
	Verdicts        *prometheus.CounterVec
	SensorToVisible prometheus.Histogram
	CommitSeconds   prometheus.Histogram
	Deliveries      *prometheus.CounterVec
	SSESubscribers  prometheus.Gauge
	HTTPRequests    *prometheus.CounterVec
	HTTPDuration    *prometheus.HistogramVec
}

// New registers every metric on a fresh registry.
func New() *Metrics {
	r := prometheus.NewRegistry()
	f := func(c prometheus.Collector) { r.MustRegister(c) }
	latency := []float64{.001, .0025, .005, .01, .025, .05, .1, .25, .5, 1, 2, 5}
	m := &Metrics{
		Registry: r,
		Frames: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_frames_total", Help: "Sensor frames scored.",
		}, []string{"plant"}),
		FramesShed: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_frames_shed_total", Help: "Frames dropped because scoring fell behind (overflow=shed).",
		}, []string{"plant"}),
		FramesDuplicate: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_frames_duplicate_total", Help: "Frames at or before the last one seen, ignored.",
		}, []string{"plant"}),
		FramesFuture: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_frames_future_total", Help: "Frames refused because they are stamped more than 5 min after they arrived.",
		}, []string{"plant"}),
		FramesUnscored: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_frames_unscored_total", Help: "Frames with a missing tag value (no score).",
		}, []string{"plant"}),
		Lag: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "alerts_source_lag_seconds", Help: "Wall time from a frame entering the service to being scored.",
		}, []string{"plant"}),
		Score: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "alerts_score", Help: "Latest smoothed anomaly score.",
		}, []string{"plant"}),
		OpenIncidents: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "alerts_open_incidents", Help: "Incidents currently in alarm.",
		}, []string{"plant"}),
		Events: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_incident_events_total", Help: "Incident events written to the log.",
		}, []string{"plant", "kind", "severity"}),
		Suppressed: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_suppressed_seconds_total", Help: "Seconds above the line inside a maintenance window.",
		}, []string{"plant"}),
		Verdicts: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_operator_verdicts_total",
			Help: "Acknowledgements by operator verdict; false_alarm / total is the live false-alarm rate.",
		}, []string{"verdict"}),
		SensorToVisible: prometheus.NewHistogram(prometheus.HistogramOpts{
			Name:    "alerts_sensor_to_visible_seconds",
			Help:    "From the frame entering the service to its incident event being committed and streamed.",
			Buckets: latency,
		}),
		CommitSeconds: prometheus.NewHistogram(prometheus.HistogramOpts{
			Name: "alerts_store_commit_seconds", Help: "Store transaction time.", Buckets: latency,
		}),
		Deliveries: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "alerts_deliveries_total", Help: "Delivery attempts by route and outcome.",
		}, []string{"route", "outcome"}),
		SSESubscribers: prometheus.NewGauge(prometheus.GaugeOpts{
			Name: "alerts_sse_subscribers", Help: "Connected stream clients.",
		}),
		HTTPRequests: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "http_requests_total", Help: "HTTP requests by route and status code.",
		}, []string{"route", "code"}),
		HTTPDuration: prometheus.NewHistogramVec(prometheus.HistogramOpts{
			Name: "http_request_duration_seconds", Help: "HTTP request duration by route.", Buckets: latency,
		}, []string{"route"}),
	}
	for _, c := range []prometheus.Collector{
		m.Frames, m.FramesShed, m.FramesDuplicate, m.FramesFuture, m.FramesUnscored, m.Lag, m.Score, m.OpenIncidents, m.Events,
		m.Suppressed, m.Verdicts, m.SensorToVisible, m.CommitSeconds, m.Deliveries, m.SSESubscribers,
		m.HTTPRequests, m.HTTPDuration,
		collectors.NewGoCollector(), collectors.NewProcessCollector(collectors.ProcessCollectorOpts{}),
	} {
		f(c)
	}
	return m
}

// Delivery implements route.Metrics.
func (m *Metrics) Delivery(route, outcome string) { m.Deliveries.WithLabelValues(route, outcome).Inc() }

// Handler serves /metrics.
func (m *Metrics) Handler() http.Handler {
	return promhttp.HandlerFor(m.Registry, promhttp.HandlerOpts{Registry: m.Registry})
}
