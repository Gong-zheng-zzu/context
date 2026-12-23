package gateway

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestToolApprovalBindsApprovalToArgumentsAndExecutesOnce(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "main.go"), []byte("package main\nconst key = \"sk-secret-value-123456789\"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	service, err := NewToolApprovalService(root, time.Minute, map[string]string{"read_project_file": "medium"})
	if err != nil {
		t.Fatal(err)
	}
	intent, err := service.Create(ToolIntentRequest{Name: "read_project_file", Arguments: json.RawMessage(`{"path":"main.go"}`), SessionID: "s", AgentID: "agent"}, "tenant", "workspace", "requester")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := service.Approve(intent.ID, "requester"); err != ErrApprovalSeparation {
		t.Fatalf("same identity approval: %v", err)
	}
	approved, err := service.Approve(intent.ID, "approver")
	if err != nil {
		t.Fatal(err)
	}
	result, err := service.Execute(intent.ID, "requester", approved.ExecutionToken)
	if err != nil {
		t.Fatal(err)
	}
	if !result.Success || !result.Redacted || result.Content == "" {
		t.Fatalf("unexpected result: %+v", result)
	}
	if _, err := service.Execute(intent.ID, "requester", approved.ExecutionToken); err == nil {
		t.Fatal("execution token was reusable")
	}
}

func TestToolApprovalRejectsPathTraversalAndUnknownTool(t *testing.T) {
	service, err := NewToolApprovalService(t.TempDir(), time.Minute, map[string]string{"read_project_file": "medium"})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := service.Create(ToolIntentRequest{Name: "shell", Arguments: json.RawMessage(`{}`), SessionID: "s", AgentID: "a"}, "t", "w", "u"); err != ErrToolNotAllowed {
		t.Fatalf("unknown tool: %v", err)
	}
	intent, err := service.Create(ToolIntentRequest{Name: "read_project_file", Arguments: json.RawMessage(`{"path":"../secret"}`), SessionID: "s", AgentID: "a"}, "t", "w", "u")
	if err != nil {
		t.Fatal(err)
	}
	approved, err := service.Approve(intent.ID, "approver")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := service.Execute(intent.ID, "u", approved.ExecutionToken); err == nil {
		t.Fatal("path traversal was allowed")
	}
}
