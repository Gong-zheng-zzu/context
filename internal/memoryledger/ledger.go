// Package memoryledger is the authority for generic memory visibility. Replica
// stores are indexes, never authorities to approve or resurrect a document.
package memoryledger

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	_ "modernc.org/sqlite"
)

var (
	ErrConflict = errors.New("memory version or state conflict")
	ErrNotFound = errors.New("memory not found in authenticated scope")
	ErrDeleting = errors.New("session is deleting or deleted; use a new session")
)

type Scope struct {
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
	UserID      string `json:"user_id"`
	SessionID   string `json:"session_id"`
}

func (s Scope) valid() bool {
	for _, v := range []string{s.TenantID, s.WorkspaceID, s.UserID, s.SessionID} {
		if strings.TrimSpace(v) == "" || strings.ContainsRune(v, 0) {
			return false
		}
	}
	return true
}
func (s Scope) key(doc string) string {
	b, _ := json.Marshal([]string{s.TenantID, s.WorkspaceID, s.UserID, s.SessionID, doc})
	return string(b)
}

type Record struct {
	Scope
	DocID       string            `json:"doc_id"`
	SourceID    string            `json:"source_id"`
	SourceType  string            `json:"source_type"`
	Decision    string            `json:"decision"`
	State       string            `json:"state"`
	ContentHash string            `json:"content_hash"`
	Content     string            `json:"-"` // only decrypted inside the service; never HTTP metadata
	TraceID     string            `json:"trace_id"`
	Replicas    map[string]string `json:"replicas"`
	Attempts    int               `json:"attempts"`
	ExpiresAt   time.Time         `json:"expires_at,omitempty"`
}

type Ledger struct {
	db   *sql.DB
	aead cipher.AEAD
	gate sync.Mutex
}

// Lock serializes writes, review promotion, retry and deletion. Hold it across
// replica I/O as well, so an in-flight retry cannot finish after deletion.
func (l *Ledger) Lock()        { l.gate.Lock() }
func (l *Ledger) Unlock()      { l.gate.Unlock() }
func (l *Ledger) Close() error { return l.db.Close() }

func Open(path string, key []byte) (*Ledger, error) {
	if len(key) != 32 {
		return nil, errors.New("ledger requires a 32-byte key")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return nil, err
	}
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	aead, err := cipher.NewGCM(block)
	if err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	l := &Ledger{db: db, aead: aead}
	_, err = db.Exec(`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA busy_timeout=5000;
 CREATE TABLE IF NOT EXISTS memory_records (
 record_key TEXT PRIMARY KEY, tenant TEXT NOT NULL, workspace TEXT NOT NULL, owner TEXT NOT NULL, session TEXT NOT NULL,
 doc TEXT NOT NULL, source_id TEXT NOT NULL, source_type TEXT NOT NULL, decision TEXT NOT NULL,
 state TEXT NOT NULL, content_hash TEXT NOT NULL, ciphertext BLOB, trace TEXT NOT NULL,
 replicas TEXT NOT NULL DEFAULT '{}', attempts INTEGER NOT NULL DEFAULT 0, expires INTEGER NOT NULL DEFAULT 0,
 next_retry INTEGER NOT NULL DEFAULT 0, retry_required INTEGER NOT NULL DEFAULT 0, reviewer TEXT NOT NULL DEFAULT '');
 CREATE INDEX IF NOT EXISTS memory_owner_session ON memory_records(owner,session);
 CREATE TABLE IF NOT EXISTS session_tombstones (owner TEXT NOT NULL, session TEXT NOT NULL, state TEXT NOT NULL, PRIMARY KEY(owner,session));`)
	if err != nil {
		db.Close()
		return nil, err
	}
	if err = os.Chmod(path, 0600); err != nil {
		db.Close()
		return nil, err
	}
	return l, nil
}

// OpenDirectory creates a random service key once. A lost key never silently
// replaces an existing database key. Back up/mount this directory as one unit.
func OpenDirectory(root string) (*Ledger, error) {
	if err := os.MkdirAll(root, 0700); err != nil {
		return nil, err
	}
	keyPath := filepath.Join(root, "ledger.key")
	key, err := os.ReadFile(keyPath)
	if errors.Is(err, os.ErrNotExist) {
		if _, e := os.Stat(filepath.Join(root, "ledger.db")); !errors.Is(e, os.ErrNotExist) {
			return nil, errors.New("ledger key missing for existing database")
		}
		key = make([]byte, 32)
		if _, err = rand.Read(key); err != nil {
			return nil, err
		}
		f, e := os.OpenFile(keyPath, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if e != nil {
			return nil, e
		}
		_, e = f.Write(key)
		if e == nil {
			e = f.Sync()
		}
		closeErr := f.Close()
		if e != nil {
			return nil, e
		}
		if closeErr != nil {
			return nil, closeErr
		}
	} else if err != nil {
		return nil, err
	}
	l, err := Open(filepath.Join(root, "ledger.db"), key)
	if err != nil {
		return nil, err
	}
	// Verify existing encrypted records now, so a wrong key fails startup.
	rows, err := l.selectRecords(context.Background(), "ciphertext IS NOT NULL", nil, 0)
	if err != nil {
		l.Close()
		return nil, err
	}
	_ = rows
	return l, nil
}

func (l *Ledger) seal(r Record) ([]byte, error) {
	nonce := make([]byte, l.aead.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return nil, err
	}
	return l.aead.Seal(nonce, nonce, []byte(r.Content), []byte(r.Scope.key(r.DocID)+r.ContentHash)), nil
}
func (l *Ledger) Put(ctx context.Context, r Record, quarantine bool) (Record, error) {
	if !r.Scope.valid() || strings.TrimSpace(r.DocID) == "" || strings.ContainsRune(r.DocID, 0) || strings.TrimSpace(r.Content) == "" {
		return Record{}, errors.New("invalid memory record")
	}
	switch r.Decision {
	case "allow", "redact", "quarantine":
	default:
		return Record{}, errors.New("invalid persistence decision")
	}
	hash := sha256.Sum256([]byte(r.Content))
	r.ContentHash = hex.EncodeToString(hash[:])
	r.State = "pending"
	if quarantine {
		r.State = "quarantined"
		r.Decision = "quarantine"
		if r.ExpiresAt.IsZero() {
			r.ExpiresAt = time.Now().Add(7 * 24 * time.Hour)
		}
	}
	cipherText, err := l.seal(r)
	if err != nil {
		return Record{}, err
	}
	tx, err := l.db.BeginTx(ctx, nil)
	if err != nil {
		return Record{}, err
	}
	defer tx.Rollback()
	var tomb string
	err = tx.QueryRowContext(ctx, "SELECT state FROM session_tombstones WHERE owner=? AND session=?", r.UserID, r.SessionID).Scan(&tomb)
	if err == nil {
		return Record{}, ErrDeleting
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return Record{}, err
	}
	var oldHash, oldState string
	err = tx.QueryRowContext(ctx, "SELECT content_hash,state FROM memory_records WHERE record_key=?", r.Scope.key(r.DocID)).Scan(&oldHash, &oldState)
	if err == nil {
		if oldHash != r.ContentHash || (oldState != "approved" && oldState != "pending" && oldState != "quarantined") {
			return Record{}, ErrConflict
		}
		tx.Rollback()
		return l.Get(ctx, r.Scope, r.DocID)
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return Record{}, err
	}
	expires := int64(0)
	if !r.ExpiresAt.IsZero() {
		expires = r.ExpiresAt.Unix()
	}
	retry := 0
	if !quarantine {
		retry = 1
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO memory_records(record_key,tenant,workspace,owner,session,doc,source_id,source_type,decision,state,content_hash,ciphertext,trace,expires,retry_required) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`, r.Scope.key(r.DocID), r.TenantID, r.WorkspaceID, r.UserID, r.SessionID, r.DocID, r.SourceID, r.SourceType, r.Decision, r.State, r.ContentHash, cipherText, r.TraceID, expires, retry)
	if err != nil {
		return Record{}, err
	}
	if err = tx.Commit(); err != nil {
		return Record{}, err
	}
	r.Replicas = map[string]string{}
	return r, nil
}

func (l *Ledger) selectRecords(ctx context.Context, where string, args []interface{}, limit int) ([]Record, error) {
	query := `SELECT tenant,workspace,owner,session,doc,source_id,source_type,decision,state,content_hash,ciphertext,trace,replicas,attempts,expires FROM memory_records WHERE ` + where + ` ORDER BY record_key`
	if limit > 0 {
		query += " LIMIT ?"
		args = append(args, limit)
	}
	rows, err := l.db.QueryContext(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []Record{}
	for rows.Next() {
		var r Record
		var blob []byte
		var replicas string
		var expires int64
		if err = rows.Scan(&r.TenantID, &r.WorkspaceID, &r.UserID, &r.SessionID, &r.DocID, &r.SourceID, &r.SourceType, &r.Decision, &r.State, &r.ContentHash, &blob, &r.TraceID, &replicas, &r.Attempts, &expires); err != nil {
			return nil, err
		}
		if len(blob) > 0 {
			n := l.aead.NonceSize()
			if len(blob) < n {
				return nil, errors.New("invalid ledger ciphertext")
			}
			plaintext, e := l.aead.Open(nil, blob[:n], blob[n:], []byte(r.Scope.key(r.DocID)+r.ContentHash))
			if e != nil {
				return nil, errors.New("ledger decryption failed")
			}
			r.Content = string(plaintext)
		}
		if err = json.Unmarshal([]byte(replicas), &r.Replicas); err != nil {
			return nil, err
		}
		if expires > 0 {
			r.ExpiresAt = time.Unix(expires, 0).UTC()
		}
		result = append(result, r)
	}
	return result, rows.Err()
}
func (l *Ledger) Get(ctx context.Context, s Scope, doc string) (Record, error) {
	rows, err := l.selectRecords(ctx, "record_key=?", []interface{}{s.key(doc)}, 1)
	if err != nil {
		return Record{}, err
	}
	if len(rows) == 0 {
		return Record{}, ErrNotFound
	}
	return rows[0], nil
}
func (l *Ledger) Visible(ctx context.Context, s Scope, doc, hash string) bool {
	var n int
	err := l.db.QueryRowContext(ctx, `SELECT count(*) FROM memory_records r WHERE record_key=? AND state='approved' AND content_hash=? AND NOT EXISTS(SELECT 1 FROM session_tombstones t WHERE t.owner=r.owner AND t.session=r.session)`, s.key(doc), hash).Scan(&n)
	return err == nil && n == 1
}
func (l *Ledger) Approved(ctx context.Context) ([]Record, error) {
	return l.selectRecords(ctx, `state='approved' AND NOT EXISTS(SELECT 1 FROM session_tombstones t WHERE t.owner=memory_records.owner AND t.session=memory_records.session)`, nil, 0)
}
func (l *Ledger) Pending(ctx context.Context, limit int) ([]Record, error) {
	return l.selectRecords(ctx, `retry_required=1 AND state IN ('pending','approved') AND next_retry<=?`, []interface{}{time.Now().Unix()}, limit)
}
func (l *Ledger) Quarantined(ctx context.Context, s Scope) ([]Record, error) {
	return l.selectRecords(ctx, `tenant=? AND workspace=? AND owner=? AND session=? AND state='quarantined' AND expires>?`, []interface{}{s.TenantID, s.WorkspaceID, s.UserID, s.SessionID, time.Now().Unix()}, 100)
}
func (l *Ledger) Review(ctx context.Context, s Scope, doc string, approve bool, reviewer string) (Record, error) {
	if strings.TrimSpace(reviewer) == "" {
		return Record{}, ErrConflict
	}
	r, err := l.Get(ctx, s, doc)
	if err != nil {
		return Record{}, err
	}
	state := "rejected"
	retry := 0
	if approve {
		state = "pending"
		retry = 1
	}
	result, err := l.db.ExecContext(ctx, `UPDATE memory_records SET state=?,reviewer=?,retry_required=?,ciphertext=CASE WHEN ?=0 THEN NULL ELSE ciphertext END WHERE record_key=? AND state='quarantined' AND expires>? AND NOT EXISTS(SELECT 1 FROM session_tombstones WHERE owner=? AND session=?)`, state, reviewer, retry, retry, s.key(doc), time.Now().Unix(), s.UserID, s.SessionID)
	if err != nil {
		return Record{}, err
	}
	n, _ := result.RowsAffected()
	if n != 1 {
		return Record{}, ErrConflict
	}
	_ = r
	return l.Get(ctx, s, doc)
}
func (l *Ledger) FinishWrite(ctx context.Context, s Scope, doc string, replicas map[string]string) error {
	complete := true
	for _, name := range []string{"vector", "bm25", "graph_2hop", "timeline"} {
		if replicas[name] != "success" {
			complete = false
		}
	}
	data, err := json.Marshal(replicas)
	if err != nil {
		return err
	}
	retry := 1
	if complete {
		retry = 0
	}
	// A successful first replica makes the approved content searchable; failures
	// remain in the outbox. No replica success keeps the record pending/invisible.
	anySuccess := false
	for _, v := range replicas {
		anySuccess = anySuccess || v == "success"
	}
	state := "pending"
	if anySuccess {
		state = "approved"
	}
	res, err := l.db.ExecContext(ctx, `UPDATE memory_records SET state=?,replicas=?,attempts=attempts+1,retry_required=?,next_retry=? WHERE record_key=? AND state IN ('pending','approved') AND NOT EXISTS(SELECT 1 FROM session_tombstones WHERE owner=? AND session=?)`, state, string(data), retry, time.Now().Add(30*time.Second).Unix(), s.key(doc), s.UserID, s.SessionID)
	if err != nil {
		return err
	}
	n, _ := res.RowsAffected()
	if n != 1 {
		return ErrConflict
	}
	return nil
}
func (l *Ledger) Expire(ctx context.Context) error {
	_, err := l.db.ExecContext(ctx, `UPDATE memory_records SET state='rejected',ciphertext=NULL,retry_required=0 WHERE state='quarantined' AND expires<=?`, time.Now().Unix())
	return err
}

func (l *Ledger) HoldForReview(ctx context.Context, scope Scope, doc string) error {
	_, err := l.db.ExecContext(ctx, `UPDATE memory_records SET state='quarantined',decision='quarantine',retry_required=0,expires=? WHERE record_key=? AND state IN ('pending','approved')`, time.Now().Add(7*24*time.Hour).Unix(), scope.key(doc))
	return err
}
func (l *Ledger) BeginDelete(ctx context.Context, user, session string) error {
	tx, err := l.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err = tx.ExecContext(ctx, `INSERT INTO session_tombstones(owner,session,state) VALUES(?,?,'deleting') ON CONFLICT(owner,session) DO NOTHING`, user, session); err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, `UPDATE memory_records SET state='deleting',retry_required=0 WHERE owner=? AND session=? AND state!='deleted'`, user, session); err != nil {
		return err
	}
	return tx.Commit()
}
func (l *Ledger) FinishDelete(ctx context.Context, user, session string) error {
	tx, err := l.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err = tx.ExecContext(ctx, `UPDATE memory_records SET state='deleted',ciphertext=NULL,replicas='{}',retry_required=0 WHERE owner=? AND session=?`, user, session); err != nil {
		return err
	}
	if _, err = tx.ExecContext(ctx, `UPDATE session_tombstones SET state='deleted' WHERE owner=? AND session=?`, user, session); err != nil {
		return err
	}
	return tx.Commit()
}

type DeletionScope struct {
	UserID    string
	SessionID string
}

func (l *Ledger) PendingDeletions(ctx context.Context) ([]DeletionScope, error) {
	rows, err := l.db.QueryContext(ctx, "SELECT owner,session FROM session_tombstones WHERE state='deleting' ORDER BY owner,session LIMIT 10")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []DeletionScope{}
	for rows.Next() {
		var scope DeletionScope
		if err = rows.Scan(&scope.UserID, &scope.SessionID); err != nil {
			return nil, err
		}
		result = append(result, scope)
	}
	return result, rows.Err()
}

func (r Record) WriteStatus() string {
	for _, s := range []string{"vector", "bm25", "graph_2hop", "timeline"} {
		if r.Replicas[s] != "success" {
			return "partial"
		}
	}
	return "completed"
}
func (r Record) String() string { return fmt.Sprintf("memory(%s,%s)", r.DocID, r.State) }
