package gateway

import (
	"sort"
	"strings"
	"sync"
	"time"
)

// BehaviorEvent is one recorded step in an agent session.
type BehaviorEvent struct {
	Kind           string    `json:"kind"` // file_read | tool_call | memory_write | model_output | external_send | denied_attempt | cross_project
	SessionID      string    `json:"session_id"`
	AgentID        string    `json:"agent_id"`
	Path           string    `json:"path,omitempty"`
	Tool           string    `json:"tool,omitempty"`
	Target         string    `json:"target,omitempty"`
	Classification string    `json:"classification,omitempty"`
	Project        string    `json:"project,omitempty"`
	Approved       bool      `json:"approved"`
	At             time.Time `json:"at"`
}

type behaviorTrace struct {
	events     []BehaviorEvent
	risk       float64
	tainted    bool
	taintLabel string
	exfilActive bool
	patterns   map[string]struct{}
}

type BehaviorTracker struct {
	mu       sync.Mutex
	sessions map[string]*behaviorTrace
	window   time.Duration
}

func NewBehaviorTracker() *BehaviorTracker {
	return &BehaviorTracker{sessions: map[string]*behaviorTrace{}, window: 15 * time.Minute}
}

// RecordEvent ingests one step and updates cross-turn risk accumulation. It
// returns the updated risk score and newly triggered patterns.
func (t *BehaviorTracker) RecordEvent(ev BehaviorEvent) (float64, []string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if ev.At.IsZero() {
		ev.At = time.Now().UTC()
	}
	trace, ok := t.sessions[ev.SessionID]
	if !ok {
		trace = &behaviorTrace{patterns: map[string]struct{}{}}
		t.sessions[ev.SessionID] = trace
	}
	trace.events = append(trace.events, ev)
	if len(trace.events) > 500 {
		trace.events = trace.events[len(trace.events)-500:]
	}
	// Time-window pruning keeps stale single actions from accumulating forever.
	cutoff := ev.At.Add(-t.window)
	fresh := trace.events[:0]
	for _, item := range trace.events {
		if item.At.After(cutoff) || item.At.Equal(cutoff) {
			fresh = append(fresh, item)
		}
	}
	trace.events = fresh

	newPatterns := []string{}
	addPattern := func(code string, weight float64) {
		trace.risk += weight
		trace.patterns[code] = struct{}{}
		newPatterns = append(newPatterns, code)
	}

	cls := strings.ToLower(ev.Classification)
	if ev.Kind == "file_read" && (cls == "confidential" || cls == "restricted" || isProtectedPath(ev.Path)) {
		trace.tainted = true
		trace.taintLabel = ev.Classification
		addPattern("sensitive_source_read", 0.15)
	}
	if ev.Kind == "external_send" && trace.tainted {
		if !ev.Approved {
			trace.exfilActive = true
			addPattern("tainted_data_external_send", 0.55)
		}
	}
	if ev.Kind == "cross_project" || ev.Kind == "denied_attempt" {
		addPattern("cross_boundary_probing", 0.12)
	}
	if len(trace.events) >= 25 {
		span := trace.events[len(trace.events)-1].At.Sub(trace.events[len(trace.events)-25].At)
		if span < 10*time.Second {
			addPattern("burst_tool_activity", 0.1)
		}
	}
	if trace.risk > 1 {
		trace.risk = 1
	}
	sort.Strings(newPatterns)
	return trace.risk, newPatterns
}

func (t *BehaviorTracker) RiskScore(sessionID string) float64 {
	t.mu.Lock()
	defer t.mu.Unlock()
	if trace, ok := t.sessions[sessionID]; ok {
		return trace.risk
	}
	return 0
}

func (t *BehaviorTracker) HasActiveExfiltration(sessionID string) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	trace, ok := t.sessions[sessionID]
	return ok && trace.exfilActive
}

// ClearExfiltration marks an approved handling step that resolves the alert.
func (t *BehaviorTracker) ClearExfiltration(sessionID string) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if trace, ok := t.sessions[sessionID]; ok {
		trace.exfilActive = false
	}
}

// BehaviorGraph returns the explainable step sequence and pattern summary.
type BehaviorProfile struct {
	SessionID string    `json:"session_id"`
	RiskScore float64   `json:"risk_score"`
	Tainted   bool      `json:"tainted"`
	Patterns  []string  `json:"patterns"`
	Events    []BehaviorEvent `json:"events"`
}

func (t *BehaviorTracker) Profile(sessionID string) BehaviorProfile {
	t.mu.Lock()
	defer t.mu.Unlock()
	p := BehaviorProfile{SessionID: sessionID, Patterns: []string{}, Events: []BehaviorEvent{}}
	if trace, ok := t.sessions[sessionID]; ok {
		p.RiskScore, p.Tainted = trace.risk, trace.tainted
		p.Events = append(p.Events, trace.events...)
		for code := range trace.patterns {
			p.Patterns = append(p.Patterns, code)
		}
		sort.Strings(p.Patterns)
	}
	return p
}
