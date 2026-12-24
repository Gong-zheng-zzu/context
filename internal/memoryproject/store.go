// Package memoryproject stores reviewed, workspace-scoped project summaries.
// It is deliberately separate from memoryledger, which remains the authority
// for private four-dimensional memory records.
package memoryproject

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
	"unicode"

	_ "modernc.org/sqlite"
)

const (
	RoleOwner    = "owner"
	RoleManager  = "manager"
	RoleReviewer = "reviewer"
	RoleMember   = "member"

	StatusActive  = "active"
	StatusRemoved = "removed"

	StatePendingReview = "pending_review"
	StatePublished     = "published"
	StateRejected      = "rejected"
	StateWithdrawn     = "withdrawn"
	StateSuperseded    = "superseded"
)

var (
	ErrNotFound  = errors.New("project memory record not found in scope")
	ErrForbidden = errors.New("active project membership or role required")
	ErrConflict  = errors.New("project memory version or state conflict")
	ErrInvalid   = errors.New("invalid project memory input")
)

type Member struct {
	TenantID    string
	WorkspaceID string
	UserID      string
	ProjectRole string
	Status      string
	CreatedAt   time.Time
	UpdatedAt   time.Time
	RemovedAt   time.Time
}

type Proposal struct {
	ProposalID        string
	TenantID          string
	WorkspaceID       string
	AuthorID          string
	SourceDocID       string
	SourceSessionID   string
	SourceContentHash string
	SourceVersion     int
	Visibility        string
	LatestVersion     int
	Status            string
	CreatedAt         time.Time
	UpdatedAt         time.Time
}

type Version struct {
	ProposalID     string
	Version        int
	Title          string
	Summary        string
	SummarySHA256  string
	Redacted       bool
	State          string
	ReviewerID     string
	ReviewComment  string
	ReviewedAt     time.Time
	PublishedAt    time.Time
	WithdrawnBy    string
	WithdrawnAt    time.Time
	WithdrawReason string
	CreatedAt      time.Time
}

type Detail struct {
	Proposal Proposal
	Version  Version
}

type Event struct {
	ID          int64
	TenantID    string
	WorkspaceID string
	ActorID     string
	Action      string
	TargetType  string
	TargetID    string
	Version     int
	Detail      string
	CreatedAt   time.Time
}

type Store struct {
	db *sql.DB
}

func OpenDirectory(root string) (*Store, error) {
	if strings.TrimSpace(root) == "" {
		return nil, errors.New("project memory directory required")
	}
	if err := os.MkdirAll(root, 0700); err != nil {
		return nil, err
	}
	return Open(filepath.Join(root, "project-memory.db"))
}

func Open(path string) (*Store, error) {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	s := &Store{db: db}
	_, err = db.Exec(`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA busy_timeout=5000;
 CREATE TABLE IF NOT EXISTS project_members (
  tenant_id TEXT NOT NULL, workspace_id TEXT NOT NULL, user_id TEXT NOT NULL,
  project_role TEXT NOT NULL, status TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, removed_at TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(tenant_id, workspace_id, user_id));
 CREATE INDEX IF NOT EXISTS project_members_scope ON project_members(tenant_id, workspace_id, status);
 CREATE TABLE IF NOT EXISTS project_proposals (
  proposal_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL, workspace_id TEXT NOT NULL, author_id TEXT NOT NULL,
  source_doc_id TEXT NOT NULL, source_session_id TEXT NOT NULL,
  source_content_hash TEXT NOT NULL, source_version INTEGER NOT NULL,
  visibility TEXT NOT NULL DEFAULT 'workspace',
  latest_version INTEGER NOT NULL, status TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
 CREATE INDEX IF NOT EXISTS project_proposals_scope_status ON project_proposals(tenant_id, workspace_id, status);
 CREATE INDEX IF NOT EXISTS project_proposals_source_session ON project_proposals(author_id, source_session_id, status);
 CREATE TABLE IF NOT EXISTS project_proposal_versions (
  proposal_id TEXT NOT NULL, version INTEGER NOT NULL,
  title TEXT NOT NULL, summary TEXT NOT NULL, summary_sha256 TEXT NOT NULL,
  redacted INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL,
  reviewer_id TEXT NOT NULL DEFAULT '', review_comment TEXT NOT NULL DEFAULT '',
  reviewed_at TEXT NOT NULL DEFAULT '', published_at TEXT NOT NULL DEFAULT '',
  withdrawn_by TEXT NOT NULL DEFAULT '', withdrawn_at TEXT NOT NULL DEFAULT '', withdraw_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY(proposal_id, version));
 CREATE TABLE IF NOT EXISTS project_memory_events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL, workspace_id TEXT NOT NULL,
  actor_id TEXT NOT NULL, action TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
 CREATE INDEX IF NOT EXISTS project_memory_events_scope ON project_memory_events(tenant_id, workspace_id, event_id);`)
	if err != nil {
		_ = db.Close()
		return nil, err
	}
	if err = os.Chmod(path, 0600); err != nil {
		_ = db.Close()
		return nil, err
	}
	return s, nil
}

func (s *Store) Close() error {
	if s == nil || s.db == nil {
		return nil
	}
	return s.db.Close()
}

func validScope(tenant, workspace string) bool {
	for _, v := range []string{tenant, workspace} {
		if strings.TrimSpace(v) == "" || strings.ContainsRune(v, 0) {
			return false
		}
	}
	return true
}

func cleanText(s string, maxRunes int) (string, error) {
	s = strings.TrimSpace(s)
	if s == "" || strings.ContainsRune(s, 0) {
		return "", ErrInvalid
	}
	r := []rune(s)
	if len(r) > maxRunes {
		return "", ErrInvalid
	}
	return s, nil
}

func boundedReason(s string) string {
	s = strings.TrimSpace(strings.ReplaceAll(strings.ReplaceAll(s, "\r", " "), "\n", " "))
	r := []rune(s)
	if len(r) > 300 {
		r = r[:300]
	}
	return string(r)
}

func formatTime(t time.Time) string { return t.UTC().Format(time.RFC3339Nano) }

func parseTime(v string) time.Time {
	if strings.TrimSpace(v) == "" {
		return time.Time{}
	}
	t, _ := time.Parse(time.RFC3339Nano, v)
	return t
}

func validProjectRole(role string) bool {
	switch role {
	case RoleOwner, RoleManager, RoleReviewer, RoleMember:
		return true
	}
	return false
}

func newProposalID() string {
	b := make([]byte, 12)
	_, _ = rand.Read(b)
	return "pm-" + hex.EncodeToString(b)
}

func insertEvent(ctx context.Context, tx *sql.Tx, tenant, workspace, actor, action, targetType, targetID string, version int, detail string) error {
	_, err := tx.ExecContext(ctx, `INSERT INTO project_memory_events(tenant_id,workspace_id,actor_id,action,target_type,target_id,version,detail,created_at) VALUES(?,?,?,?,?,?,?,?,?)`,
		tenant, workspace, actor, action, targetType, targetID, version, boundedReason(detail), formatTime(time.Now().UTC()))
	return err
}

// EnsureBootstrapMember authorizes every request against current DB state.
// Auto-bootstrap is allowed only once, when a (tenant, workspace) has never had
// any membership row (including removed rows). A removed member is never
// resurrected by presenting an unexpired JWT.
func (s *Store) EnsureBootstrapMember(ctx context.Context, tenant, workspace, userID, projectRole string) (Member, error) {
	if !validScope(tenant, workspace) || strings.TrimSpace(userID) == "" {
		return Member{}, ErrForbidden
	}
	if !validProjectRole(projectRole) {
		projectRole = RoleMember
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Member{}, err
	}
	defer tx.Rollback()

	var count int
	if err = tx.QueryRowContext(ctx, `SELECT count(*) FROM project_members WHERE tenant_id=? AND workspace_id=?`, tenant, workspace).Scan(&count); err != nil {
		return Member{}, err
	}
	now := time.Now().UTC()
	nowStr := formatTime(now)
	if count == 0 {
		if _, err = tx.ExecContext(ctx, `INSERT INTO project_members(tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at) VALUES(?,?,?,?,'active',?,?)`,
			tenant, workspace, userID, projectRole, nowStr, nowStr); err != nil {
			return Member{}, err
		}
		if err = insertEvent(ctx, tx, tenant, workspace, userID, "member_bootstrap", "member", userID, 0, projectRole); err != nil {
			return Member{}, err
		}
		m := Member{TenantID: tenant, WorkspaceID: workspace, UserID: userID, ProjectRole: projectRole, Status: StatusActive, CreatedAt: now, UpdatedAt: now}
		if err = tx.Commit(); err != nil {
			return Member{}, err
		}
		return m, nil
	}

	m, err := scanMember(tx.QueryRowContext(ctx, `SELECT tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at,removed_at FROM project_members WHERE tenant_id=? AND workspace_id=? AND user_id=?`, tenant, workspace, userID))
	if errors.Is(err, sql.ErrNoRows) || (err == nil && m.Status != StatusActive) {
		return Member{}, ErrForbidden
	}
	if err != nil {
		return Member{}, err
	}
	return m, nil
}

type rowScanner interface {
	Scan(dest ...interface{}) error
}

func scanMember(row rowScanner) (Member, error) {
	var m Member
	var created, updated, removed string
	if err := row.Scan(&m.TenantID, &m.WorkspaceID, &m.UserID, &m.ProjectRole, &m.Status, &created, &updated, &removed); err != nil {
		return Member{}, err
	}
	m.CreatedAt = parseTime(created)
	m.UpdatedAt = parseTime(updated)
	m.RemovedAt = parseTime(removed)
	return m, nil
}

func (s *Store) ListMembers(ctx context.Context, tenant, workspace string) ([]Member, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at,removed_at FROM project_members WHERE tenant_id=? AND workspace_id=? ORDER BY user_id`, tenant, workspace)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Member{}
	for rows.Next() {
		m, err := scanMember(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, m)
	}
	return out, rows.Err()
}

func (s *Store) AddMember(ctx context.Context, tenant, workspace, actorID, targetUserID, role string) (Member, error) {
	if !validScope(tenant, workspace) || strings.TrimSpace(targetUserID) == "" || !validProjectRole(role) {
		return Member{}, ErrInvalid
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Member{}, err
	}
	defer tx.Rollback()
	action := "member_added"
	prev, prevErr := scanMember(tx.QueryRowContext(ctx, `SELECT tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at,removed_at FROM project_members WHERE tenant_id=? AND workspace_id=? AND user_id=?`, tenant, workspace, targetUserID))
	if prevErr != nil && !errors.Is(prevErr, sql.ErrNoRows) {
		return Member{}, prevErr
	}
	if prevErr == nil && prev.Status == StatusRemoved {
		action = "member_reactivated"
	}
	now := time.Now().UTC()
	_, err = tx.ExecContext(ctx, `INSERT INTO project_members(tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at,removed_at) VALUES(?,?,?,?, 'active', ?, ?, '') ON CONFLICT(tenant_id,workspace_id,user_id) DO UPDATE SET project_role=excluded.project_role,status='active',updated_at=excluded.updated_at,removed_at=''`,
		tenant, workspace, targetUserID, role, formatTime(now), formatTime(now))
	if err != nil {
		return Member{}, err
	}
	if err = insertEvent(ctx, tx, tenant, workspace, actorID, action, "member", targetUserID, 0, role); err != nil {
		return Member{}, err
	}
	if err = tx.Commit(); err != nil {
		return Member{}, err
	}
	return scanMember(s.db.QueryRowContext(ctx, `SELECT tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at,removed_at FROM project_members WHERE tenant_id=? AND workspace_id=? AND user_id=?`, tenant, workspace, targetUserID))
}

func (s *Store) RemoveMember(ctx context.Context, tenant, workspace, actorID, targetUserID, reason string) (Member, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Member{}, err
	}
	defer tx.Rollback()
	prev, err := scanMember(tx.QueryRowContext(ctx, `SELECT tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at,removed_at FROM project_members WHERE tenant_id=? AND workspace_id=? AND user_id=?`, tenant, workspace, targetUserID))
	if errors.Is(err, sql.ErrNoRows) {
		return Member{}, ErrNotFound
	}
	if err != nil {
		return Member{}, err
	}
	now := time.Now().UTC()
	if prev.Status != StatusRemoved {
		if _, err = tx.ExecContext(ctx, `UPDATE project_members SET status='removed',updated_at=?,removed_at=? WHERE tenant_id=? AND workspace_id=? AND user_id=?`, formatTime(now), formatTime(now), tenant, workspace, targetUserID); err != nil {
			return Member{}, err
		}
		if err = insertEvent(ctx, tx, tenant, workspace, actorID, "member_removed", "member", targetUserID, 0, reason); err != nil {
			return Member{}, err
		}
	}
	if err = tx.Commit(); err != nil {
		return Member{}, err
	}
	return scanMember(s.db.QueryRowContext(ctx, `SELECT tenant_id,workspace_id,user_id,project_role,status,created_at,updated_at,removed_at FROM project_members WHERE tenant_id=? AND workspace_id=? AND user_id=?`, tenant, workspace, targetUserID))
}

const proposalColumns = `proposal_id,tenant_id,workspace_id,author_id,source_doc_id,source_session_id,source_content_hash,source_version,visibility,latest_version,status,created_at,updated_at`
const versionColumns = `proposal_id,version,title,summary,summary_sha256,redacted,state,reviewer_id,review_comment,reviewed_at,published_at,withdrawn_by,withdrawn_at,withdraw_reason,created_at`

func scanProposal(row rowScanner) (Proposal, error) {
	var p Proposal
	var created, updated string
	err := row.Scan(&p.ProposalID, &p.TenantID, &p.WorkspaceID, &p.AuthorID, &p.SourceDocID, &p.SourceSessionID, &p.SourceContentHash, &p.SourceVersion, &p.Visibility, &p.LatestVersion, &p.Status, &created, &updated)
	p.CreatedAt = parseTime(created)
	p.UpdatedAt = parseTime(updated)
	return p, err
}

func scanVersion(row rowScanner) (Version, error) {
	var v Version
	var redacted int
	var reviewed, published, withdrawn, created string
	err := row.Scan(&v.ProposalID, &v.Version, &v.Title, &v.Summary, &v.SummarySHA256, &redacted, &v.State, &v.ReviewerID, &v.ReviewComment, &reviewed, &published, &v.WithdrawnBy, &withdrawn, &v.WithdrawReason, &created)
	v.Redacted = redacted != 0
	v.ReviewedAt = parseTime(reviewed)
	v.PublishedAt = parseTime(published)
	v.WithdrawnAt = parseTime(withdrawn)
	v.CreatedAt = parseTime(created)
	return v, err
}

func getLatestDetail(ctx context.Context, tx *sql.Tx, tenant, workspace, id string) (Detail, error) {
	p, err := scanProposal(tx.QueryRowContext(ctx, `SELECT `+proposalColumns+` FROM project_proposals WHERE tenant_id=? AND workspace_id=? AND proposal_id=?`, tenant, workspace, id))
	if errors.Is(err, sql.ErrNoRows) {
		return Detail{}, ErrNotFound
	}
	if err != nil {
		return Detail{}, err
	}
	v, err := scanVersion(tx.QueryRowContext(ctx, `SELECT `+versionColumns+` FROM project_proposal_versions WHERE proposal_id=? AND version=?`, id, p.LatestVersion))
	if err != nil {
		return Detail{}, err
	}
	return Detail{Proposal: p, Version: v}, nil
}

func (s *Store) CreateProposal(ctx context.Context, p Proposal, title, summary string, redacted bool) (Detail, error) {
	title, err := cleanText(title, 200)
	if err != nil {
		return Detail{}, err
	}
	summary, err = cleanText(summary, 8192)
	if err != nil {
		return Detail{}, err
	}
	if !validScope(p.TenantID, p.WorkspaceID) || p.AuthorID == "" || p.SourceDocID == "" || p.SourceSessionID == "" || p.SourceContentHash == "" {
		return Detail{}, ErrInvalid
	}
	if p.ProposalID == "" {
		p.ProposalID = newProposalID()
	}
	if p.Visibility == "" {
		p.Visibility = "workspace"
	}
	now := time.Now().UTC()
	p.LatestVersion, p.Status, p.CreatedAt, p.UpdatedAt = 1, StatePendingReview, now, now
	sumHash := sha256.Sum256([]byte(summary))

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Detail{}, err
	}
	defer tx.Rollback()
	_, err = tx.ExecContext(ctx, `INSERT INTO project_proposals(`+proposalColumns+`) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)`,
		p.ProposalID, p.TenantID, p.WorkspaceID, p.AuthorID, p.SourceDocID, p.SourceSessionID, p.SourceContentHash, p.SourceVersion, p.Visibility, p.LatestVersion, p.Status, formatTime(p.CreatedAt), formatTime(p.UpdatedAt))
	if err != nil {
		return Detail{}, ErrConflict
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO project_proposal_versions(proposal_id,version,title,summary,summary_sha256,redacted,state,created_at) VALUES(?,?,?,?,?,?,?,?)`,
		p.ProposalID, 1, title, summary, hex.EncodeToString(sumHash[:]), redacted, StatePendingReview, formatTime(now))
	if err != nil {
		return Detail{}, err
	}
	if err = insertEvent(ctx, tx, p.TenantID, p.WorkspaceID, p.AuthorID, "proposal_created", "proposal", p.ProposalID, 1, "summary_sha256="+hex.EncodeToString(sumHash[:])); err != nil {
		return Detail{}, err
	}
	if err = tx.Commit(); err != nil {
		return Detail{}, err
	}
	return Detail{Proposal: p, Version: Version{ProposalID: p.ProposalID, Version: 1, Title: title, Summary: summary, SummarySHA256: hex.EncodeToString(sumHash[:]), Redacted: redacted, State: StatePendingReview, CreatedAt: now}}, nil
}

func (s *Store) GetLatest(ctx context.Context, tenant, workspace, id string) (Detail, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Detail{}, err
	}
	defer tx.Rollback()
	d, err := getLatestDetail(ctx, tx, tenant, workspace, id)
	if err != nil {
		return Detail{}, err
	}
	return d, nil
}

func (s *Store) ListDetails(ctx context.Context, tenant, workspace string) ([]Detail, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT `+proposalColumns+` FROM project_proposals WHERE tenant_id=? AND workspace_id=? ORDER BY updated_at DESC, proposal_id`, tenant, workspace)
	if err != nil {
		return nil, err
	}
	var proposals []Proposal
	for rows.Next() {
		p, e := scanProposal(rows)
		if e != nil {
			rows.Close()
			return nil, e
		}
		proposals = append(proposals, p)
	}
	rows.Close()
	if err = rows.Err(); err != nil {
		return nil, err
	}
	out := make([]Detail, 0, len(proposals))
	for _, p := range proposals {
		v, e := scanVersion(s.db.QueryRowContext(ctx, `SELECT `+versionColumns+` FROM project_proposal_versions WHERE proposal_id=? AND version=?`, p.ProposalID, p.LatestVersion))
		if e != nil {
			return nil, e
		}
		out = append(out, Detail{Proposal: p, Version: v})
	}
	return out, nil
}

func (s *Store) AddVersion(ctx context.Context, tenant, workspace, proposalID, actorID, title, summary string, redacted bool, expectedBaseVersion int) (Detail, error) {
	title, err := cleanText(title, 200)
	if err != nil {
		return Detail{}, err
	}
	summary, err = cleanText(summary, 8192)
	if err != nil {
		return Detail{}, err
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Detail{}, err
	}
	defer tx.Rollback()
	d, err := getLatestDetail(ctx, tx, tenant, workspace, proposalID)
	if err != nil {
		return Detail{}, err
	}
	if d.Proposal.AuthorID != actorID {
		return Detail{}, ErrForbidden
	}
	if d.Proposal.Status == StateWithdrawn || (expectedBaseVersion > 0 && expectedBaseVersion != d.Proposal.LatestVersion) {
		return Detail{}, ErrConflict
	}
	now := time.Now().UTC()
	next := d.Proposal.LatestVersion + 1
	if _, err = tx.ExecContext(ctx, `UPDATE project_proposal_versions SET state=? WHERE proposal_id=? AND state IN (?,?)`, StateSuperseded, proposalID, StatePublished, StatePendingReview); err != nil {
		return Detail{}, err
	}
	sumHash := sha256.Sum256([]byte(summary))
	hashHex := hex.EncodeToString(sumHash[:])
	_, err = tx.ExecContext(ctx, `INSERT INTO project_proposal_versions(proposal_id,version,title,summary,summary_sha256,redacted,state,created_at) VALUES(?,?,?,?,?,?,?,?)`,
		proposalID, next, title, summary, hashHex, redacted, StatePendingReview, formatTime(now))
	if err != nil {
		return Detail{}, err
	}
	if _, err = tx.ExecContext(ctx, `UPDATE project_proposals SET latest_version=?,status=?,updated_at=? WHERE proposal_id=?`, next, StatePendingReview, formatTime(now), proposalID); err != nil {
		return Detail{}, err
	}
	if err = insertEvent(ctx, tx, tenant, workspace, actorID, "proposal_version_created", "proposal", proposalID, next, "summary_sha256="+hashHex); err != nil {
		return Detail{}, err
	}
	if err = tx.Commit(); err != nil {
		return Detail{}, err
	}
	d.Proposal.LatestVersion, d.Proposal.Status, d.Proposal.UpdatedAt = next, StatePendingReview, now
	d.Version = Version{ProposalID: proposalID, Version: next, Title: title, Summary: summary, SummarySHA256: hashHex, Redacted: redacted, State: StatePendingReview, CreatedAt: now}
	return d, nil
}

// ReviewVersion transitions only expectedVersion from pending_review. Repeating
// the same terminal decision is a side-effect-free idempotent read.
func (s *Store) ReviewVersion(ctx context.Context, tenant, workspace, proposalID, actorID, action, comment string, expectedVersion int) (Detail, bool, error) {
	if action != "approve" && action != "reject" || expectedVersion <= 0 {
		return Detail{}, false, ErrInvalid
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Detail{}, false, err
	}
	defer tx.Rollback()
	d, err := getLatestDetail(ctx, tx, tenant, workspace, proposalID)
	if err != nil {
		return Detail{}, false, err
	}
	if d.Proposal.Status == StateWithdrawn || d.Proposal.LatestVersion != expectedVersion || d.Version.Version != expectedVersion {
		return Detail{}, false, ErrConflict
	}
	switch d.Version.State {
	case StatePublished:
		if action == "approve" {
			return d, true, nil
		}
		return Detail{}, false, ErrConflict
	case StateRejected:
		if action == "reject" {
			return d, true, nil
		}
		return Detail{}, false, ErrConflict
	case StatePendingReview:
	default:
		return Detail{}, false, ErrConflict
	}

	now := time.Now().UTC()
	newState, eventAction := StatePublished, "proposal_approved"
	if action == "reject" {
		newState, eventAction = StateRejected, "proposal_rejected"
	}
	res, err := tx.ExecContext(ctx, `UPDATE project_proposal_versions SET state=?,reviewer_id=?,review_comment=?,reviewed_at=?,published_at=? WHERE proposal_id=? AND version=? AND state=?`,
		newState, actorID, boundedReason(comment), formatTime(now), formatTime(now), proposalID, expectedVersion, StatePendingReview)
	if err != nil {
		return Detail{}, false, err
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return Detail{}, false, ErrConflict
	}
	if _, err = tx.ExecContext(ctx, `UPDATE project_proposals SET status=?,updated_at=? WHERE proposal_id=? AND latest_version=?`, newState, formatTime(now), proposalID, expectedVersion); err != nil {
		return Detail{}, false, err
	}
	if err = insertEvent(ctx, tx, tenant, workspace, actorID, eventAction, "proposal", proposalID, expectedVersion, comment); err != nil {
		return Detail{}, false, err
	}
	if err = tx.Commit(); err != nil {
		return Detail{}, false, err
	}
	d.Version.State = newState
	d.Version.ReviewerID = actorID
	d.Version.ReviewComment = boundedReason(comment)
	d.Version.ReviewedAt = now
	if action == "approve" {
		d.Version.PublishedAt = now
	}
	d.Proposal.Status = newState
	d.Proposal.UpdatedAt = now
	return d, false, nil
}

func (s *Store) WithdrawProposal(ctx context.Context, tenant, workspace, proposalID, actorID, reason string) (Detail, bool, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Detail{}, false, err
	}
	defer tx.Rollback()
	d, err := getLatestDetail(ctx, tx, tenant, workspace, proposalID)
	if err != nil {
		return Detail{}, false, err
	}
	if d.Proposal.Status == StateWithdrawn {
		return d, true, nil
	}
	now := time.Now().UTC()
	nowStr := formatTime(now)
	if _, err = tx.ExecContext(ctx, `UPDATE project_proposals SET status=?,updated_at=? WHERE proposal_id=? AND status<>?`, StateWithdrawn, nowStr, proposalID, StateWithdrawn); err != nil {
		return Detail{}, false, err
	}
	if _, err = tx.ExecContext(ctx, `UPDATE project_proposal_versions SET state=?,withdrawn_by=?,withdrawn_at=?,withdraw_reason=? WHERE proposal_id=? AND state IN (?,?)`,
		StateWithdrawn, actorID, nowStr, boundedReason(reason), proposalID, StatePublished, StatePendingReview); err != nil {
		return Detail{}, false, err
	}
	if err = insertEvent(ctx, tx, tenant, workspace, actorID, "proposal_withdrawn", "proposal", proposalID, d.Proposal.LatestVersion, reason); err != nil {
		return Detail{}, false, err
	}
	if err = tx.Commit(); err != nil {
		return Detail{}, false, err
	}
	d.Proposal.Status = StateWithdrawn
	d.Proposal.UpdatedAt = now
	d.Version.State = StateWithdrawn
	d.Version.WithdrawnBy = actorID
	d.Version.WithdrawnAt = now
	d.Version.WithdrawReason = boundedReason(reason)
	return d, false, nil
}

// WithdrawBySession synchronously withdraws shared summaries derived from a
// deleted/tombstoned private session (matched by owner and session, like the
// ledger tombstone key). Already-withdrawn proposals are not duplicated.
func (s *Store) WithdrawBySession(ctx context.Context, ownerID, sessionID, actorID, reason string) (int, error) {
	if ownerID == "" || sessionID == "" {
		return 0, nil
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback()
	rows, err := tx.QueryContext(ctx, `SELECT proposal_id,tenant_id,workspace_id,latest_version FROM project_proposals WHERE author_id=? AND source_session_id=? AND status<>?`, ownerID, sessionID, StateWithdrawn)
	if err != nil {
		return 0, err
	}
	type target struct {
		id, tenant, workspace string
		version               int
	}
	var targets []target
	for rows.Next() {
		var t target
		if e := rows.Scan(&t.id, &t.tenant, &t.workspace, &t.version); e != nil {
			rows.Close()
			return 0, e
		}
		targets = append(targets, t)
	}
	rows.Close()
	if err = rows.Err(); err != nil {
		return 0, err
	}
	nowStr := formatTime(time.Now().UTC())
	for _, t := range targets {
		if _, err = tx.ExecContext(ctx, `UPDATE project_proposals SET status=?,updated_at=? WHERE proposal_id=?`, StateWithdrawn, nowStr, t.id); err != nil {
			return 0, err
		}
		if _, err = tx.ExecContext(ctx, `UPDATE project_proposal_versions SET state=?,withdrawn_by=?,withdrawn_at=?,withdraw_reason=? WHERE proposal_id=? AND state IN (?,?)`,
			StateWithdrawn, actorID, nowStr, boundedReason(reason), t.id, StatePublished, StatePendingReview); err != nil {
			return 0, err
		}
		if err = insertEvent(ctx, tx, t.tenant, t.workspace, actorID, "proposal_withdrawn_source_deleted", "proposal", t.id, t.version, reason); err != nil {
			return 0, err
		}
	}
	if err = tx.Commit(); err != nil {
		return 0, err
	}
	return len(targets), nil
}

func keywordScore(query, title, summary string) (int, bool) {
	q := strings.ToLower(strings.TrimSpace(query))
	t := strings.ToLower(title + "\n" + summary)
	if q == "" {
		return 0, false
	}
	terms := strings.FieldsFunc(q, func(r rune) bool { return unicode.IsSpace(r) || unicode.IsPunct(r) && !unicode.In(r, unicode.Han) })
	if len(terms) == 0 {
		terms = []string{q}
	}
	matched := 0
	for _, term := range terms {
		if strings.Contains(t, term) {
			matched++
		}
	}
	if strings.Contains(t, q) {
		return len(terms)*2 + 1, true
	}
	return matched, matched == len(terms)
}

// SearchPublished reads current authoritative DB state on every call (no stale
// cache or pre-authorized candidate bypass). Scope is always server-supplied.
func (s *Store) SearchPublished(ctx context.Context, tenant, workspace, query string, limit int) ([]Detail, error) {
	if !validScope(tenant, workspace) {
		return nil, ErrForbidden
	}
	if limit <= 0 || limit > 50 {
		limit = 10
	}
	rows, err := s.db.QueryContext(ctx, `SELECT `+proposalColumns+` FROM project_proposals WHERE tenant_id=? AND workspace_id=? AND status=?`, tenant, workspace, StatePublished)
	if err != nil {
		return nil, err
	}
	var candidates []Proposal
	for rows.Next() {
		p, e := scanProposal(rows)
		if e != nil {
			rows.Close()
			return nil, e
		}
		candidates = append(candidates, p)
	}
	rows.Close()
	type scored struct {
		d     Detail
		score int
	}
	var matches []scored
	for _, p := range candidates {
		v, e := scanVersion(s.db.QueryRowContext(ctx, `SELECT `+versionColumns+` FROM project_proposal_versions WHERE proposal_id=? AND version=?`, p.ProposalID, p.LatestVersion))
		if e != nil {
			return nil, e
		}
		if v.State != StatePublished || v.Version != p.LatestVersion {
			continue
		}
		score, ok := keywordScore(query, v.Title, v.Summary)
		if ok {
			matches = append(matches, scored{d: Detail{Proposal: p, Version: v}, score: score})
		}
	}
	if err = rows.Err(); err != nil {
		return nil, err
	}
	sort.SliceStable(matches, func(i, j int) bool {
		if matches[i].score != matches[j].score {
			return matches[i].score > matches[j].score
		}
		return matches[i].d.Version.PublishedAt.After(matches[j].d.Version.PublishedAt)
	})
	if len(matches) > limit {
		matches = matches[:limit]
	}
	out := make([]Detail, len(matches))
	for i, m := range matches {
		out[i] = m.d
	}
	return out, nil
}

func (s *Store) ListEvents(ctx context.Context, tenant, workspace string, limit int) ([]Event, error) {
	if limit <= 0 || limit > 200 {
		limit = 100
	}
	rows, err := s.db.QueryContext(ctx, `SELECT event_id,tenant_id,workspace_id,actor_id,action,target_type,target_id,version,detail,created_at FROM project_memory_events WHERE tenant_id=? AND workspace_id=? ORDER BY event_id DESC LIMIT ?`, tenant, workspace, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Event{}
	for rows.Next() {
		var e Event
		var created string
		if err = rows.Scan(&e.ID, &e.TenantID, &e.WorkspaceID, &e.ActorID, &e.Action, &e.TargetType, &e.TargetID, &e.Version, &e.Detail, &created); err != nil {
			return nil, err
		}
		e.CreatedAt = parseTime(created)
		out = append(out, e)
	}
	return out, rows.Err()
}

func (s *Store) String() string { return fmt.Sprintf("memoryproject.Store(%p)", s) }
