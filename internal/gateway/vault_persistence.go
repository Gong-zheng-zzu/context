package gateway

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"time"
)

const (
	vaultKeyFileName  = "vault.key"
	vaultDataFileName = "vault.enc"
)

// On-disk format of vault.enc:
//   - Plaintext before encryption is a JSON object {sessionID: persistedSession}.
//     time.Time fields serialize with encoding/json's RFC3339Nano format and
//     round-trip losslessly. counters uses PlaceholderCategory (string) keys.
//   - Encryption is AES-256-GCM with a fresh random 12-byte nonce per write.
//   - The file content is raw binary: nonce (12 bytes) || ciphertext (with GCM tag),
//     NOT base64 encoded. Atomic write is done via temp file + os.Rename.

type persistedTokenEntry struct {
	Token string `json:"token"`
	Value string `json:"value"`
}

type persistedSession struct {
	ByValue    map[string]persistedTokenEntry `json:"by_value"`
	ByToken    map[string]string              `json:"by_token"`
	Counters   map[PlaceholderCategory]int    `json:"counters"`
	LastAccess time.Time                      `json:"last_access"`
}

func (p *CredentialProxy) initPersistence() {
	dir := os.Getenv("CREDENTIAL_VAULT_DIR")
	if dir == "" {
		return
	}
	p.vaultDir = dir
	if err := os.MkdirAll(dir, 0o700); err != nil {
		p.persistErr = fmt.Errorf("create credential vault dir: %w", err)
		return
	}
	key, err := loadOrCreateVaultKey(dir)
	if err != nil {
		p.persistErr = err
		return
	}
	p.vaultKey = key
	if err := p.loadPersistedVault(); err != nil {
		// Fail closed: leave sessions empty (and persistErr recorded) so old tokens
		// can never resolve to wrong secrets, while the gateway still starts.
		p.sessions = map[string]*sessionVault{}
		p.persistErr = err
	}
}

func loadOrCreateVaultKey(dir string) ([]byte, error) {
	if envKey := os.Getenv("CREDENTIAL_VAULT_KEY"); envKey != "" {
		if len(envKey) == 64 {
			if decoded, err := hex.DecodeString(envKey); err == nil && len(decoded) == 32 {
				return decoded, nil
			}
		}
		sum := sha256.Sum256([]byte(envKey))
		return sum[:], nil
	}
	keyPath := filepath.Join(dir, vaultKeyFileName)
	raw, err := os.ReadFile(keyPath)
	if err == nil {
		if len(raw) != 32 {
			return nil, fmt.Errorf("vault key %s has invalid length %d (want 32)", keyPath, len(raw))
		}
		return raw, nil
	}
	if !errors.Is(err, os.ErrNotExist) {
		return nil, fmt.Errorf("read vault key: %w", err)
	}
	key := make([]byte, 32)
	if _, err := io.ReadFull(rand.Reader, key); err != nil {
		return nil, fmt.Errorf("generate vault key: %w", err)
	}
	// O_EXCL avoids clobbering a key another process created concurrently.
	f, err := os.OpenFile(keyPath, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if errors.Is(err, os.ErrExist) {
		raw, readErr := os.ReadFile(keyPath)
		if readErr != nil {
			return nil, fmt.Errorf("read concurrently created vault key: %w", readErr)
		}
		if len(raw) != 32 {
			return nil, fmt.Errorf("concurrently created vault key has invalid length %d", len(raw))
		}
		return raw, nil
	}
	if err != nil {
		return nil, fmt.Errorf("create vault key file: %w", err)
	}
	_, writeErr := f.Write(key)
	closeErr := f.Close()
	_ = os.Chmod(keyPath, 0o600)
	if writeErr != nil {
		_ = os.Remove(keyPath)
		return nil, fmt.Errorf("write vault key: %w", writeErr)
	}
	if closeErr != nil {
		return nil, fmt.Errorf("close vault key file: %w", closeErr)
	}
	return key, nil
}

// loadPersistedVault reads and decrypts vault.enc. A missing file is first startup.
func (p *CredentialProxy) loadPersistedVault() error {
	data, err := os.ReadFile(filepath.Join(p.vaultDir, vaultDataFileName))
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return fmt.Errorf("read encrypted vault: %w", err)
	}
	plain, err := decryptVaultBytes(data, p.vaultKey)
	if err != nil {
		return err
	}
	var stored map[string]persistedSession
	if err := json.Unmarshal(plain, &stored); err != nil {
		return fmt.Errorf("unmarshal vault data: %w", err)
	}
	now := time.Now()
	for id, ps := range stored {
		if ps.LastAccess.IsZero() || now.Sub(ps.LastAccess) > p.ttl {
			continue
		}
		v := &sessionVault{
			byValue:    make(map[string]tokenEntry, len(ps.ByValue)),
			byToken:    make(map[string]string, len(ps.ByToken)),
			counters:   make(map[PlaceholderCategory]int, len(ps.Counters)),
			lastAccess: ps.LastAccess,
		}
		for k, entry := range ps.ByValue {
			v.byValue[k] = tokenEntry{token: entry.Token, value: entry.Value}
		}
		for k, val := range ps.ByToken {
			v.byToken[k] = val
		}
		for k, n := range ps.Counters {
			v.counters[k] = n
		}
		p.sessions[id] = v
	}
	return nil
}

func decryptVaultBytes(data, key []byte) ([]byte, error) {
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, fmt.Errorf("init vault cipher: %w", err)
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return nil, fmt.Errorf("init vault gcm: %w", err)
	}
	if len(data) < gcm.NonceSize() {
		return nil, errors.New("encrypted vault file too short")
	}
	nonce, ciphertext := data[:gcm.NonceSize()], data[gcm.NonceSize():]
	plain, err := gcm.Open(nil, nonce, ciphertext, nil)
	if err != nil {
		return nil, fmt.Errorf("decrypt vault data: %w", err)
	}
	return plain, nil
}

// persistLocked writes unexpired sessions atomically. Caller must hold p.mu and
// must have checked that persistence is enabled (p.vaultDir != "").
func (p *CredentialProxy) persistLocked() error {
	now := time.Now()
	stored := make(map[string]persistedSession, len(p.sessions))
	for id, v := range p.sessions {
		if now.Sub(v.lastAccess) > p.ttl {
			continue
		}
		ps := persistedSession{
			ByValue:    make(map[string]persistedTokenEntry, len(v.byValue)),
			ByToken:    make(map[string]string, len(v.byToken)),
			Counters:   make(map[PlaceholderCategory]int, len(v.counters)),
			LastAccess: v.lastAccess,
		}
		for k, entry := range v.byValue {
			ps.ByValue[k] = persistedTokenEntry{Token: entry.token, Value: entry.value}
		}
		for k, val := range v.byToken {
			ps.ByToken[k] = val
		}
		for k, n := range v.counters {
			ps.Counters[k] = n
		}
		stored[id] = ps
	}
	plain, err := json.Marshal(stored)
	if err != nil {
		return fmt.Errorf("marshal vault data: %w", err)
	}
	encrypted, err := encryptVaultBytes(plain, p.vaultKey)
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(p.vaultDir, "vault-*.tmp")
	if err != nil {
		return fmt.Errorf("create temp vault file: %w", err)
	}
	tmpPath := tmp.Name()
	defer os.Remove(tmpPath) // no-op after successful rename
	if _, err := tmp.Write(encrypted); err != nil {
		tmp.Close()
		return fmt.Errorf("write temp vault file: %w", err)
	}
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		return fmt.Errorf("chmod temp vault file: %w", err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("close temp vault file: %w", err)
	}
	if err := os.Rename(tmpPath, filepath.Join(p.vaultDir, vaultDataFileName)); err != nil {
		return fmt.Errorf("replace vault file: %w", err)
	}
	return nil
}

func encryptVaultBytes(plain, key []byte) ([]byte, error) {
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, fmt.Errorf("init vault cipher: %w", err)
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return nil, fmt.Errorf("init vault gcm: %w", err)
	}
	nonce := make([]byte, gcm.NonceSize())
	if _, err := io.ReadFull(rand.Reader, nonce); err != nil {
		return nil, fmt.Errorf("generate vault nonce: %w", err)
	}
	return gcm.Seal(nonce, nonce, plain, nil), nil
}
