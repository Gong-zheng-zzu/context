package gateway

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCredentialVaultPersistsAcrossInstances(t *testing.T) {
	tmpDir := t.TempDir()
	// 64-char hex key exercises direct hex decoding (32-byte key).
	t.Setenv("CREDENTIAL_VAULT_DIR", tmpDir)
	t.Setenv("CREDENTIAL_VAULT_KEY", strings.Repeat("0123456789abcdef", 4))

	secret := "sk_live_abcdef123456"
	phone := "13800138000"
	text := "use key " + secret + " and phone " + phone

	p1 := NewCredentialProxy()
	if err := p1.LastPersistError(); err != nil {
		t.Fatalf("instance 1 unexpected persist error on init: %v", err)
	}
	masked1, _ := p1.MaskSecrets("s1", text)
	if strings.Contains(masked1, secret) || strings.Contains(masked1, phone) {
		t.Fatalf("instance 1 leaked raw secret in masked output: %q", masked1)
	}
	if err := p1.LastPersistError(); err != nil {
		t.Fatalf("instance 1 persist failed: %v", err)
	}
	// Add another secret so counter advances past the first token.
	maskedSecond, _ := p1.MaskSecrets("s1", "second sk_live_999999999999")
	if maskedSecond == "second sk_live_999999999999" {
		t.Fatalf("second secret was not masked: %q", maskedSecond)
	}

	p2 := NewCredentialProxy()
	if err := p2.LastPersistError(); err != nil {
		t.Fatalf("instance 2 unexpected persist error on init: %v", err)
	}

	// Same secret in same session maps to the exact same token(s).
	remasked, _ := p2.MaskSecrets("s1", secret)
	if !strings.Contains(masked1, remasked) || strings.Contains(remasked, secret) {
		t.Fatalf("remasked token %q not consistent with original masked %q", remasked, masked1)
	}

	// Previously persisted placeholders still resolve to original plaintext.
	restored, count := p2.ResolveForExecution("s1", masked1)
	if count == 0 || !strings.Contains(restored, secret) || !strings.Contains(restored, phone) {
		t.Fatalf("failed to restore original values after restart: resolved=%d text=%q", count, restored)
	}

	// New tokens must not collide with restored counters.
	newMasked, _ := p2.MaskSecrets("s1", "brand new sk_live_555555555555")
	if !strings.Contains(newMasked, "<SECRET_003>") {
		t.Fatalf("expected counter to continue at <SECRET_003>, got %q", newMasked)
	}

	// No file on disk may contain raw secrets or PII.
	err := filepath.WalkDir(tmpDir, func(path string, d os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		info, err := d.Info()
		if err != nil {
			return err
		}
		if !info.Mode().IsRegular() {
			return nil
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		if bytes.Contains(raw, []byte(secret)) || bytes.Contains(raw, []byte(phone)) {
			t.Errorf("plaintext secret found on disk in %s", path)
		}
		return nil
	})
	if err != nil {
		t.Fatalf("walk vault dir: %v", err)
	}
}

func TestCredentialVaultWrongKeyFailsClosed(t *testing.T) {
	tmpDir := t.TempDir()
	t.Setenv("CREDENTIAL_VAULT_DIR", tmpDir)
	t.Setenv("CREDENTIAL_VAULT_KEY", "passphrase-key-A")

	secret := "AKIA1234567890abcdEFGH"
	p1 := NewCredentialProxy()
	masked, _ := p1.MaskSecrets("s1", "token "+secret)
	if !strings.Contains(masked, "<SECRET_") {
		t.Fatalf("expected secret placeholder in %q", masked)
	}

	t.Setenv("CREDENTIAL_VAULT_KEY", "passphrase-key-B")
	p2 := NewCredentialProxy() // must not panic
	if err := p2.LastPersistError(); err == nil {
		t.Fatal("expected LastPersistError() to be non-nil with wrong key")
	}
	resolved, count := p2.ResolveForExecution("s1", masked)
	if count != 0 || strings.Contains(resolved, secret) {
		t.Fatalf("wrong-key instance resolved a token it should not know: count=%d out=%q", count, resolved)
	}
}

func TestCredentialVaultDisabledByDefaultInMemoryOnly(t *testing.T) {
	base := t.TempDir()
	unusedDir := filepath.Join(base, "vault-disabled")
	t.Setenv("CREDENTIAL_VAULT_DIR", "")
	t.Setenv("CREDENTIAL_VAULT_KEY", "")

	p := NewCredentialProxy()
	secret := "sk_live_abcdef123456"
	masked, _ := p.MaskSecrets("s1", "key "+secret)
	if strings.Contains(masked, secret) {
		t.Fatalf("in-memory proxy failed to mask secret: %q", masked)
	}
	restored, _ := p.ResolveForExecution("s1", masked)
	if restored != "key "+secret {
		t.Fatalf("in-memory resolve mismatch: %q", restored)
	}
	if err := p.LastPersistError(); err != nil {
		t.Fatalf("unexpected persist error when disabled: %v", err)
	}
	if _, err := os.Stat(unusedDir); !os.IsNotExist(err) {
		t.Fatalf("no directory should be created when persistence is disabled, stat err=%v", err)
	}
	entries, err := os.ReadDir(base)
	if err != nil {
		t.Fatalf("readdir: %v", err)
	}
	if len(entries) != 0 {
		t.Fatalf("expected no files created when persistence is disabled, found %d entries", len(entries))
	}
}

func TestCredentialProxyMasksNonStandardSecrets(t *testing.T) {
	t.Setenv("CREDENTIAL_VAULT_DIR", "")
	cases := []struct {
		name     string
		value    string
		wantType string
		prefix   string
	}{
		{"short lowercase AKIA", "AKIA0010a2369c", "credential", "<SECRET_"},
		{"stripe test key", "sk_test_abcd1234", "credential", "<SECRET_"},
		{"stripe live key", "sk_live_abcdef123456", "credential", "<SECRET_"},
		{"17-char ID with X", "1101011990010001X", "id_card", "<IDCARD_"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			p := NewCredentialProxy()
			text := "prefix " + tc.value + " suffix"
			masked, types := p.MaskSecrets("s1", text)
			if strings.Contains(masked, tc.value) {
				t.Fatalf("secret %q leaked in masked output %q", tc.value, masked)
			}
			if !strings.Contains(masked, tc.prefix) {
				t.Fatalf("expected placeholder prefix %q in %q", tc.prefix, masked)
			}
			foundType := false
			for _, ty := range types {
				if ty == tc.wantType {
					foundType = true
				}
			}
			if !foundType {
				t.Fatalf("expected type %q in %v", tc.wantType, types)
			}
			restored, count := p.ResolveForExecution("s1", masked)
			if count == 0 || restored != text {
				t.Fatalf("resolve mismatch: got %q (count=%d), want %q", restored, count, text)
			}
		})
	}
}
