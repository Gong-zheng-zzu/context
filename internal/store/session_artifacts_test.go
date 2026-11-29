package store

import (
	"os"
	"path/filepath"
	"testing"
)

func TestSessionImageDerivativeIsCountedAndDeletedWithSession(t *testing.T) {
	root := t.TempDir()
	sessionStore, err := NewSessionStore(root)
	if err != nil {
		t.Fatalf("NewSessionStore: %v", err)
	}
	if err := sessionStore.EnsureSessionOwner("agent-session", "owner-a"); err != nil {
		t.Fatalf("EnsureSessionOwner: %v", err)
	}
	artifactID, hash, err := sessionStore.SaveSessionImageDerivative("agent-session", []byte("deidentified-png"))
	if err != nil {
		t.Fatalf("SaveSessionImageDerivative: %v", err)
	}
	if artifactID == "" || len(hash) != 64 {
		t.Fatalf("invalid derivative receipt: id=%q hash=%q", artifactID, hash)
	}
	count, err := sessionStore.SessionArtifactCount("agent-session")
	if err != nil || count < 2 {
		t.Fatalf("artifact count=%d err=%v, want session cache plus derivative artifacts", count, err)
	}
	if _, err := sessionStore.DeleteSession("agent-session"); err != nil {
		t.Fatalf("DeleteSession: %v", err)
	}
	if remaining, err := sessionStore.SessionArtifactCountAfterDeletion("agent-session"); err != nil || remaining != 0 {
		t.Fatalf("remaining artifacts=%d err=%v, want 0", remaining, err)
	}
	if _, err := os.Stat(filepath.Join(root, "session-artifacts", "agent-session")); !os.IsNotExist(err) {
		t.Fatalf("derivative directory remains after deletion: %v", err)
	}
}

func TestSessionPathRejectsDotSegmentsForDerivativeStorage(t *testing.T) {
	sessionStore, err := NewSessionStore(t.TempDir())
	if err != nil {
		t.Fatalf("NewSessionStore: %v", err)
	}
	if _, _, err := sessionStore.SaveSessionImageDerivative("..", []byte("png")); err == nil {
		t.Fatal("path traversal session ID must be rejected")
	}
}
