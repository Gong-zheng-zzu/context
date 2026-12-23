package gateway

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestHighRiskToolRequiresTwoDistinctApprovers(t *testing.T) {
	root := t.TempDir()
	_ = os.WriteFile(filepath.Join(root, "main.go"), []byte("package main"), 0600)
	s, _ := NewToolApprovalService(root, time.Minute, map[string]string{"read_project_file": "high"})
	intent, _ := s.Create(ToolIntentRequest{Name: "read_project_file", Arguments: json.RawMessage(`{"path":"main.go"}`), SessionID: "s", AgentID: "a"}, "t", "w", "u")
	first, err := s.Approve(intent.ID, "boss1")
	if err != nil || first.State != ToolIntentPending || first.ExecutionToken != "" {
		t.Fatalf("single approval should not grant execution token: %+v err=%v", first, err)
	}
	if _, err := s.Approve(intent.ID, "boss1"); !errors.Is(err, ErrApprovalSeparation) {
		t.Fatalf("same approver must not count twice: %v", err)
	}
	second, err := s.Approve(intent.ID, "boss2")
	if err != nil || second.State != ToolIntentApproved || second.ExecutionToken == "" {
		t.Fatalf("expected second approval to issue token: %+v err=%v", second, err)
	}
	if _, err := s.Execute(intent.ID, "u", second.ExecutionToken); err != nil {
		t.Fatalf("execution failed after dual approval: %v", err)
	}
}

func TestPolicyVersionChangeInvalidatesApprovalAndAudits(t *testing.T) {
	root := t.TempDir()
	_ = os.WriteFile(filepath.Join(root, "a.txt"), []byte("hello"), 0600)
	s, _ := NewToolApprovalService(root, time.Minute, map[string]string{"read_project_file": "medium"})
	version := "v1"
	s.SetPolicyVersionFunc(func() string { return version })
	intent, _ := s.Create(ToolIntentRequest{Name: "read_project_file", Arguments: json.RawMessage(`{"path":"a.txt"}`), SessionID: "s", AgentID: "a"}, "t", "w", "u")
	approved, _ := s.Approve(intent.ID, "approver")
	version = "v2"
	_, err := s.Execute(intent.ID, "u", approved.ExecutionToken)
	if !errors.Is(err, ErrPolicyVersionChange) {
		t.Fatalf("expected policy change error, got %v", err)
	}
	events, ok := s.Audit(intent.ID)
	if !ok || len(events) < 3 || events[len(events)-1].Outcome != "denied" {
		t.Fatalf("expected denial audit event: %+v", events)
	}
}

func TestProtectedCredentialFilesAreBlockedAndAudited(t *testing.T) {
	root := t.TempDir()
	_ = os.WriteFile(filepath.Join(root, ".env"), []byte("DATABASE_PASSWORD=supersecret123"), 0600)
	s, _ := NewToolApprovalService(root, time.Minute, map[string]string{"read_project_file": "medium"})
	intent, _ := s.Create(ToolIntentRequest{Name: "read_project_file", Arguments: json.RawMessage(`{"path":".env"}`), SessionID: "s", AgentID: "a"}, "t", "w", "u")
	approved, _ := s.Approve(intent.ID, "approver")
	res, err := s.Execute(intent.ID, "u", approved.ExecutionToken)
	if !errors.Is(err, ErrProtectedPathDenied) || res.Success {
		t.Fatalf(".env must not be readable by default: %+v %v", res, err)
	}
	events, _ := s.Audit(intent.ID)
	last := events[len(events)-1]
	if last.Outcome != "denied" {
		t.Fatalf("expected denied audit record, got %+v", last)
	}
}

func TestRejectAndListToolsNeverLeakTokens(t *testing.T) {
	s, _ := NewToolApprovalService(t.TempDir(), time.Minute, map[string]string{"read_project_file": "low"})
	intent, _ := s.Create(ToolIntentRequest{Name: "read_project_file", Arguments: json.RawMessage(`{"path":"x"}`), SessionID: "s", AgentID: "a"}, "tenant-1", "w", "u1")
	_, _ = s.Create(ToolIntentRequest{Name: "read_project_file", Arguments: json.RawMessage(`{"path":"y"}`), SessionID: "s", AgentID: "a"}, "tenant-2", "w", "u2")
	list := s.List("tenant-1", "w", "u1", false)
	if len(list) != 1 || list[0].ID != intent.ID {
		t.Fatalf("cross-tenant list leakage: %+v", list)
	}
	rejected, err := s.Reject(intent.ID, "boss", "not needed")
	if err != nil || rejected.State != ToolIntentRejected {
		t.Fatalf("reject failed: %+v %v", rejected, err)
	}
	if _, err := s.Approve(intent.ID, "other-boss"); !errors.Is(err, ErrIntentState) {
		t.Fatalf("rejected intent must not be approvable: %v", err)
	}
}
