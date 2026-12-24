package api

import (
	"context"
	"errors"
	"io"
	"log"
	"net/http"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/contextkeeper/service/internal/memoryledger"
	"github.com/contextkeeper/service/internal/memoryproject"
	"github.com/contextkeeper/service/internal/middleware"
	"github.com/contextkeeper/service/internal/security"
	"github.com/contextkeeper/service/internal/store"
	"github.com/gin-gonic/gin"
)

const projectMemoryStage = "project_memory"

type projectProposalView struct {
	ID          string `json:"id"`
	Version     int    `json:"version"`
	State       string `json:"state"`
	Status      string `json:"status"`
	Title       string `json:"title"`
	Summary     string `json:"summary"`
	SourceDocID string `json:"source_doc_id"`
	SourceRef   string `json:"source_ref"`
	Visibility  string `json:"visibility"`
	AuthorID    string `json:"author_id,omitempty"`
	ReviewerID  string `json:"reviewer_id,omitempty"`
	ReviewedAt  string `json:"reviewed_at,omitempty"`
	PublishedAt string `json:"published_at,omitempty"`
	Redacted    bool   `json:"redacted"`
}

// projectSearchItem is the strict D8 whitelist: no private session ID, raw
// content, author ledger payload or unapproved field can be serialized.
type projectSearchItem struct {
	ID          string `json:"id"`
	Title       string `json:"title"`
	Summary     string `json:"summary"`
	SourceDocID string `json:"source_doc_id"`
	SourceRef   string `json:"source_ref"`
	Version     int    `json:"version"`
	PublishedAt string `json:"published_at"`
	Visibility  string `json:"visibility"`
}

func newProjectProposalView(d memoryproject.Detail) projectProposalView {
	return projectProposalView{
		ID: d.Proposal.ProposalID, Version: d.Version.Version,
		State: d.Version.State, Status: d.Proposal.Status,
		Title: d.Version.Title, Summary: d.Version.Summary,
		SourceDocID: d.Proposal.SourceDocID, SourceRef: d.Proposal.SourceDocID,
		Visibility: d.Proposal.Visibility, AuthorID: d.Proposal.AuthorID,
		ReviewerID: d.Version.ReviewerID, ReviewedAt: formatProjectTime(d.Version.ReviewedAt),
		PublishedAt: formatProjectTime(d.Version.PublishedAt), Redacted: d.Version.Redacted,
	}
}

func newProjectSearchItem(d memoryproject.Detail) projectSearchItem {
	return projectSearchItem{
		ID: d.Proposal.ProposalID, Title: d.Version.Title, Summary: d.Version.Summary,
		SourceDocID: d.Proposal.SourceDocID, SourceRef: d.Proposal.SourceDocID,
		Version: d.Version.Version, PublishedAt: formatProjectTime(d.Version.PublishedAt),
		Visibility: d.Proposal.Visibility,
	}
}

func formatProjectTime(t time.Time) string {
	if t.IsZero() {
		return ""
	}
	return t.UTC().Format(time.RFC3339)
}

func (h *Handler) initializeProjectMemory() {
	if h == nil || h.config == nil || strings.TrimSpace(h.config.StoragePath) == "" {
		return
	}
	s, err := memoryproject.OpenDirectory(filepath.Join(h.config.StoragePath, "project-memory"))
	if err != nil {
		log.Printf("[ProjectMemory] independent store unavailable; shared memory endpoints will fail closed: %v", err)
		return
	}
	h.projectMemory = s
}

func (h *Handler) SetProjectMemoryStore(s *memoryproject.Store) {
	if h != nil {
		h.projectMemory = s
	}
}

// RegisterProjectMemoryRoutes mounts shared project memory below a route group
// that already enforces JWT authentication (and rate limiting in production).
// Private routes under /v1/memory/* are intentionally untouched.
func (h *Handler) RegisterProjectMemoryRoutes(group *gin.RouterGroup) {
	group.POST("/v1/project-memory/proposals", h.HandleProjectProposalCreate)
	group.GET("/v1/project-memory/proposals", h.HandleProjectProposalList)
	group.POST("/v1/project-memory/proposals/:id/versions", h.HandleProjectProposalVersionCreate)
	group.POST("/v1/project-memory/proposals/:id/review", h.HandleProjectProposalReview)
	group.POST("/v1/project-memory/search", h.HandleProjectMemorySearch)
	group.POST("/v1/project-memory/:id/withdraw", h.HandleProjectMemoryWithdraw)
	group.GET("/v1/project-memory/members", h.HandleProjectMembersList)
	group.POST("/v1/project-memory/members", h.HandleProjectMemberAdd)
	group.POST("/v1/project-memory/members/:user_id/remove", h.HandleProjectMemberRemove)
	group.GET("/v1/project-memory/events", h.HandleProjectEventsList)
}

func projectIdentity(c *gin.Context) (string, string, string, string, bool) {
	uid, ok := middleware.GetUserID(c)
	if !ok || strings.TrimSpace(uid) == "" {
		writeCompetitionError(c, http.StatusUnauthorized, projectMemoryStage, "missing authenticated user identity")
		return "", "", "", "", false
	}
	base := memoryScope(c, uid, "")
	role, _ := middleware.GetRole(c)
	return uid, base.TenantID, base.WorkspaceID, role, true
}

func defaultProjectRole(jwtRole string) string {
	switch jwtRole {
	case "admin":
		return memoryproject.RoleManager
	case "security_auditor":
		return memoryproject.RoleReviewer
	default:
		return memoryproject.RoleMember
	}
}

func canReviewProject(m memoryproject.Member, jwtRole string) bool {
	if m.Status != memoryproject.StatusActive {
		return false
	}
	switch m.ProjectRole {
	case memoryproject.RoleOwner, memoryproject.RoleManager, memoryproject.RoleReviewer:
		return true
	}
	return jwtRole == "admin" || jwtRole == "security_auditor"
}

func canManageProjectMembers(m memoryproject.Member, jwtRole string) bool {
	if m.Status != memoryproject.StatusActive {
		return false
	}
	switch m.ProjectRole {
	case memoryproject.RoleOwner, memoryproject.RoleManager:
		return true
	}
	return jwtRole == "admin"
}

func (h *Handler) requireProjectMember(c *gin.Context) (memoryproject.Member, string, string, string, string, bool) {
	uid, tenant, workspace, role, ok := projectIdentity(c)
	if !ok {
		return memoryproject.Member{}, "", "", "", "", false
	}
	if h == nil || h.projectMemory == nil {
		writeCompetitionUnavailable(c, projectMemoryStage, "project memory store is unavailable")
		return memoryproject.Member{}, "", "", "", "", false
	}
	m, err := h.projectMemory.EnsureBootstrapMember(c.Request.Context(), tenant, workspace, uid, defaultProjectRole(role))
	if errors.Is(err, memoryproject.ErrForbidden) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "active project membership required or membership revoked")
		return memoryproject.Member{}, "", "", "", "", false
	}
	if err != nil {
		writeCompetitionUnavailable(c, projectMemoryStage, "project membership could not be verified")
		return memoryproject.Member{}, "", "", "", "", false
	}
	return m, uid, tenant, workspace, role, true
}

func projectScopeOverride(tenant, workspace, user, jwtTenant, jwtWorkspace, uid string) bool {
	return (tenant != "" && tenant != jwtTenant) || (workspace != "" && workspace != jwtWorkspace) || (user != "" && user != uid)
}

func writeProjectStoreError(c *gin.Context, err error) {
	switch {
	case errors.Is(err, memoryproject.ErrInvalid):
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid project memory input")
	case errors.Is(err, memoryproject.ErrForbidden):
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "project role or ownership does not permit this action")
	case errors.Is(err, memoryproject.ErrNotFound):
		writeCompetitionError(c, http.StatusNotFound, projectMemoryStage, "project memory proposal not found in authenticated scope")
	case errors.Is(err, memoryproject.ErrConflict):
		writeCompetitionError(c, http.StatusConflict, projectMemoryStage, "project memory version or review state conflict")
	default:
		writeCompetitionError(c, http.StatusInternalServerError, projectMemoryStage, "project memory store operation failed")
	}
}

// sanitizeProjectSummary runs the production memory decision chain plus the
// sensitive detector on both title and summary. It never falls back to raw text
// when detection is unavailable or residual sensitive matches remain.
func (h *Handler) sanitizeProjectSummary(ctx context.Context, title, summary, sourceType, sourceID string) (string, string, bool, int, string) {
	title, summary = strings.TrimSpace(title), strings.TrimSpace(summary)
	if title == "" || summary == "" || utf8.RuneCountInString(title) > 200 || utf8.RuneCountInString(summary) > 8192 {
		return "", "", false, http.StatusBadRequest, "bounded non-empty title and summary are required"
	}
	if h.securityService == nil {
		return "", "", false, http.StatusServiceUnavailable, "security decision service unavailable; publication refused"
	}
	if strings.TrimSpace(sourceType) == "" {
		sourceType = "document"
	}
	if sourceID == "" {
		sourceID = "project-summary-review"
	}
	analysis := h.analyzeMemory(ctx, title+"\n"+summary, security.MemorySourceIdentity{
		ID: sourceID, SourceType: sourceType, PolicyVersion: security.MemorySourcePolicyVersion,
	})
	switch analysis.Decision {
	case "allow", "redact":
	default:
		if analysis.Decision == "insufficient_evidence" {
			return "", "", false, http.StatusServiceUnavailable, "summary threat detection unavailable; publication refused"
		}
		return "", "", false, http.StatusUnprocessableEntity, "summary rejected by security admission policy"
	}

	detector := h.securityService.GetDetector()
	if detector == nil {
		detector = security.NewDetector()
	}
	cleanTitle, titleInfos := detector.DetectAndRedact(title)
	cleanSummary, summaryInfos := detector.DetectAndRedact(summary)
	redacted := analysis.Redacted || len(titleInfos) > 0 || len(summaryInfos) > 0
	for pass := 0; pass < 3 && (len(titleInfos) > 0 || len(summaryInfos) > 0); pass++ {
		if len(titleInfos) > 0 {
			cleanTitle, titleInfos = detector.DetectAndRedact(cleanTitle)
		}
		if len(summaryInfos) > 0 {
			cleanSummary, summaryInfos = detector.DetectAndRedact(cleanSummary)
		}
	}
	if len(titleInfos) > 0 || len(summaryInfos) > 0 || strings.TrimSpace(cleanSummary) == "" {
		return "", "", false, http.StatusUnprocessableEntity, "summary has no verified safe derivative"
	}
	combined := cleanTitle + "\n" + cleanSummary
	if len(security.DetectAgentMemoryThreatsForSource(combined, sourceType)) > 0 || security.MemoryInstructionNeedsReview(combined) {
		return "", "", false, http.StatusUnprocessableEntity, "redacted summary still triggers security policy"
	}
	return strings.TrimSpace(cleanTitle), strings.TrimSpace(cleanSummary), redacted, 0, ""
}

func (h *Handler) redactProjectReason(reason string) string {
	reason = strings.TrimSpace(reason)
	if reason == "" {
		return ""
	}
	detector := security.NewDetector()
	if h != nil && h.securityService != nil && h.securityService.GetDetector() != nil {
		detector = h.securityService.GetDetector()
	}
	safe, _ := detector.DetectAndRedact(reason)
	return safe
}

func (h *Handler) sourceRecordVisible(ctx context.Context, p memoryproject.Proposal) (memoryledger.Record, bool) {
	if h.memoryLedger == nil {
		return memoryledger.Record{}, false
	}
	scope := memoryledger.Scope{TenantID: p.TenantID, WorkspaceID: p.WorkspaceID, UserID: p.AuthorID, SessionID: p.SourceSessionID}
	h.memoryLedger.Lock()
	defer h.memoryLedger.Unlock()
	rec, err := h.memoryLedger.Get(ctx, scope, p.SourceDocID)
	if err != nil || rec.Decision != "allow" && rec.Decision != "redact" || rec.State != "approved" {
		return rec, false
	}
	if p.SourceContentHash != "" && rec.ContentHash != p.SourceContentHash {
		return rec, false
	}
	return rec, h.memoryLedger.Visible(ctx, scope, rec.DocID, rec.ContentHash)
}

type projectProposalRequest struct {
	SourceSessionID   string `json:"source_session_id"`
	SourceDocID       string `json:"source_doc_id"`
	Title             string `json:"title"`
	Summary           string `json:"summary"`
	SourceContentHash string `json:"source_content_hash"`
	TenantID          string `json:"tenant_id"`
	WorkspaceID       string `json:"workspace_id"`
	UserID            string `json:"user_id"`
}

func (h *Handler) HandleProjectProposalCreate(c *gin.Context) {
	var req projectProposalRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid proposal request body")
		return
	}
	_, uid, tenant, workspace, _, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if projectScopeOverride(req.TenantID, req.WorkspaceID, req.UserID, tenant, workspace, uid) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "tenant, workspace or user scope cannot be overridden")
		return
	}
	req.SourceSessionID = strings.TrimSpace(req.SourceSessionID)
	req.SourceDocID = strings.TrimSpace(req.SourceDocID)
	if req.SourceSessionID == "" || req.SourceDocID == "" {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "source_session_id and source_doc_id are required")
		return
	}
	if h.memoryLedger == nil {
		writeCompetitionUnavailable(c, projectMemoryStage, "encrypted private memory ledger unavailable")
		return
	}
	if h.securityService == nil {
		writeCompetitionUnavailable(c, projectMemoryStage, "security decision service unavailable; publication refused")
		return
	}
	if h.contextService != nil && h.contextService.SessionStore() != nil {
		if err := verifyExistingSessionOwner(h.contextService.SessionStore(), req.SourceSessionID, uid); err != nil {
			if errors.Is(err, store.ErrSessionOwnerConflict) {
				writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "session is not owned by authenticated user")
				return
			}
			writeCompetitionError(c, http.StatusInternalServerError, projectMemoryStage, "session ownership could not be verified")
			return
		}
	}

	scope := memoryledger.Scope{TenantID: tenant, WorkspaceID: workspace, UserID: uid, SessionID: req.SourceSessionID}
	h.memoryLedger.Lock()
	rec, getErr := h.memoryLedger.Get(c.Request.Context(), scope, req.SourceDocID)
	visible := getErr == nil && h.memoryLedger.Visible(c.Request.Context(), scope, req.SourceDocID, rec.ContentHash)
	h.memoryLedger.Unlock()
	if getErr != nil {
		writeCompetitionError(c, http.StatusNotFound, projectMemoryStage, "private source memory not found in authenticated user scope")
		return
	}
	if rec.Decision != "allow" && rec.Decision != "redact" {
		writeCompetitionError(c, http.StatusUnprocessableEntity, projectMemoryStage, "source memory decision does not permit publication")
		return
	}
	if rec.State != "approved" || !visible {
		writeCompetitionError(c, http.StatusUnprocessableEntity, projectMemoryStage, "source memory must be approved, non-quarantined and not deleted")
		return
	}
	if req.SourceContentHash != "" && req.SourceContentHash != rec.ContentHash {
		writeCompetitionError(c, http.StatusConflict, projectMemoryStage, "source content hash does not match the current private record")
		return
	}

	cleanTitle, cleanSummary, redacted, rejectStatus, rejectReason := h.sanitizeProjectSummary(c.Request.Context(), req.Title, req.Summary, rec.SourceType, rec.SourceID)
	if rejectStatus != 0 {
		writeCompetitionError(c, rejectStatus, projectMemoryStage, rejectReason)
		return
	}
	d, err := h.projectMemory.CreateProposal(c.Request.Context(), memoryproject.Proposal{
		TenantID: tenant, WorkspaceID: workspace, AuthorID: uid,
		SourceDocID: req.SourceDocID, SourceSessionID: req.SourceSessionID,
		SourceContentHash: rec.ContentHash, SourceVersion: 1, Visibility: "workspace",
	}, cleanTitle, cleanSummary, redacted)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	audit := h.appendRuntimeAudit(c, "project_memory_proposal_created", "pending_review", map[string]interface{}{
		"proposal_id": d.Proposal.ProposalID, "doc_id": d.Proposal.SourceDocID, "version": 1, "redacted": redacted,
	})
	c.JSON(http.StatusCreated, gin.H{"success": true, "trace_id": competitionTraceID(c), "proposal": newProjectProposalView(d), "audit_event_hash": audit})
}

type projectVersionRequest struct {
	Title       string `json:"title"`
	Summary     string `json:"summary"`
	BaseVersion int    `json:"base_version"`
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
}

func (h *Handler) HandleProjectProposalVersionCreate(c *gin.Context) {
	var req projectVersionRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid version request body")
		return
	}
	_, uid, tenant, workspace, _, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if projectScopeOverride(req.TenantID, req.WorkspaceID, "", tenant, workspace, uid) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "tenant or workspace scope cannot be overridden")
		return
	}
	proposalID := c.Param("id")
	current, err := h.projectMemory.GetLatest(c.Request.Context(), tenant, workspace, proposalID)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	if current.Proposal.AuthorID != uid {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "only the source author may submit a new version")
		return
	}
	if current.Proposal.Status == memoryproject.StateWithdrawn || (req.BaseVersion > 0 && req.BaseVersion != current.Proposal.LatestVersion) {
		writeCompetitionError(c, http.StatusConflict, projectMemoryStage, "proposal withdrawn or base version is stale")
		return
	}
	if _, visible := h.sourceRecordVisible(c.Request.Context(), current.Proposal); !visible {
		writeCompetitionError(c, http.StatusConflict, projectMemoryStage, "source private memory is no longer approved or was deleted")
		return
	}
	cleanTitle, cleanSummary, redacted, rejectStatus, rejectReason := h.sanitizeProjectSummary(c.Request.Context(), req.Title, req.Summary, "document", current.Proposal.SourceDocID)
	if rejectStatus != 0 {
		writeCompetitionError(c, rejectStatus, projectMemoryStage, rejectReason)
		return
	}
	d, err := h.projectMemory.AddVersion(c.Request.Context(), tenant, workspace, proposalID, uid, cleanTitle, cleanSummary, redacted, req.BaseVersion)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	audit := h.appendRuntimeAudit(c, "project_memory_version_created", "pending_review", map[string]interface{}{
		"proposal_id": proposalID, "version": d.Version.Version, "redacted": redacted,
	})
	c.JSON(http.StatusCreated, gin.H{"success": true, "trace_id": competitionTraceID(c), "proposal": newProjectProposalView(d), "audit_event_hash": audit})
}

func (h *Handler) HandleProjectProposalList(c *gin.Context) {
	m, uid, tenant, workspace, role, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	details, err := h.projectMemory.ListDetails(c.Request.Context(), tenant, workspace)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	reviewer := canReviewProject(m, role)
	views := make([]projectProposalView, 0, len(details))
	for _, d := range details {
		if !reviewer && d.Proposal.AuthorID != uid && d.Version.State != memoryproject.StatePublished {
			continue
		}
		views = append(views, newProjectProposalView(d))
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "proposals": views, "count": len(views)})
}

type projectReviewRequest struct {
	Action      string `json:"action"`
	Version     *int   `json:"version"`
	Comment     string `json:"comment"`
	Title       string `json:"title"`
	Summary     string `json:"summary"`
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
}

func (h *Handler) HandleProjectProposalReview(c *gin.Context) {
	var req projectReviewRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid review request body")
		return
	}
	m, uid, tenant, workspace, role, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if projectScopeOverride(req.TenantID, req.WorkspaceID, "", tenant, workspace, uid) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "tenant or workspace scope cannot be overridden")
		return
	}
	if strings.TrimSpace(req.Summary) != "" || strings.TrimSpace(req.Title) != "" {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "modified title or summary requires a new version before review")
		return
	}
	if req.Action != "approve" && req.Action != "reject" || req.Version == nil || *req.Version <= 0 {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "action approve/reject and positive version are required")
		return
	}
	proposalID := c.Param("id")
	detail, err := h.projectMemory.GetLatest(c.Request.Context(), tenant, workspace, proposalID)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	if detail.Proposal.AuthorID == uid {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "author cannot review own proposal")
		return
	}
	if !canReviewProject(m, role) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "independent reviewer or manager role required")
		return
	}
	if *req.Version != detail.Proposal.LatestVersion || detail.Version.Version != *req.Version {
		writeCompetitionError(c, http.StatusConflict, projectMemoryStage, "review version does not match current proposal version")
		return
	}
	if req.Action == "approve" && detail.Proposal.Status != memoryproject.StateWithdrawn && detail.Version.State == memoryproject.StatePendingReview {
		if h.securityService == nil {
			writeCompetitionUnavailable(c, projectMemoryStage, "security service unavailable; review not applied")
			return
		}
		if _, visible := h.sourceRecordVisible(c.Request.Context(), detail.Proposal); !visible {
			_, _, _ = h.projectMemory.WithdrawProposal(c.Request.Context(), tenant, workspace, proposalID, "system", "source_private_memory_unavailable_during_review")
			writeCompetitionError(c, http.StatusConflict, projectMemoryStage, "source private memory is no longer approved or was deleted; proposal withdrawn")
			return
		}
		detector := h.securityService.GetDetector()
		if detector == nil {
			detector = security.NewDetector()
		}
		safeSummary, infos := detector.DetectAndRedact(detail.Version.Summary)
		sourceType := "document"
		if safeSummary != detail.Version.Summary || len(infos) > 0 || len(security.DetectAgentMemoryThreatsForSource(safeSummary, sourceType)) > 0 {
			writeCompetitionError(c, http.StatusUnprocessableEntity, projectMemoryStage, "stored summary no longer passes immutable safety policy")
			return
		}
	}

	updated, duplicate, err := h.projectMemory.ReviewVersion(c.Request.Context(), tenant, workspace, proposalID, uid, req.Action, h.redactProjectReason(req.Comment), *req.Version)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	audit := ""
	if !duplicate {
		audit = h.appendRuntimeAudit(c, "project_memory_review", updated.Version.State, map[string]interface{}{
			"proposal_id": proposalID, "version": updated.Version.Version, "action": req.Action, "reviewer": uid,
		})
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "duplicate": duplicate, "proposal": newProjectProposalView(updated), "audit_event_hash": audit})
}

type projectSearchRequest struct {
	Query       string `json:"query"`
	Limit       int    `json:"limit"`
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
}

func (h *Handler) HandleProjectMemorySearch(c *gin.Context) {
	var req projectSearchRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid search request body")
		return
	}
	_, _, tenant, workspace, _, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if projectScopeOverride(req.TenantID, req.WorkspaceID, "", tenant, workspace, "") {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "tenant or workspace scope cannot be overridden")
		return
	}
	req.Query = strings.TrimSpace(req.Query)
	if req.Query == "" || utf8.RuneCountInString(req.Query) > 512 {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "non-empty query up to 512 characters is required")
		return
	}
	if h.memoryLedger == nil {
		writeCompetitionUnavailable(c, projectMemoryStage, "private source authority unavailable; shared search refused")
		return
	}
	limit := req.Limit
	if limit <= 0 || limit > 50 {
		limit = 10
	}
	details, err := h.projectMemory.SearchPublished(c.Request.Context(), tenant, workspace, req.Query, 50)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	items := make([]projectSearchItem, 0, limit)
	for _, d := range details {
		// Re-check the private source authority on every request so a deleted
		// session cannot survive via project index or cache state.
		if _, visible := h.sourceRecordVisible(c.Request.Context(), d.Proposal); !visible {
			_, _, _ = h.projectMemory.WithdrawProposal(c.Request.Context(), tenant, workspace, d.Proposal.ProposalID, "system", "source_private_memory_revoked_or_deleted")
			continue
		}
		items = append(items, newProjectSearchItem(d))
		if len(items) >= limit {
			break
		}
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "count": len(items), "results": items})
}

type projectWithdrawRequest struct {
	Reason      string `json:"reason"`
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
}

func (h *Handler) HandleProjectMemoryWithdraw(c *gin.Context) {
	var req projectWithdrawRequest
	if err := c.ShouldBindJSON(&req); err != nil && !errors.Is(err, io.EOF) {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid withdraw request body")
		return
	}
	m, _, tenant, workspace, role, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if projectScopeOverride(req.TenantID, req.WorkspaceID, "", tenant, workspace, "") {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "tenant or workspace scope cannot be overridden")
		return
	}
	if !canReviewProject(m, role) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "reviewer or manager role required to withdraw a shared summary")
		return
	}
	proposalID := c.Param("id")
	d, duplicate, err := h.projectMemory.WithdrawProposal(c.Request.Context(), tenant, workspace, proposalID, m.UserID, h.redactProjectReason(req.Reason))
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	audit := ""
	if !duplicate {
		audit = h.appendRuntimeAudit(c, "project_memory_withdrawn", memoryproject.StateWithdrawn, map[string]interface{}{
			"proposal_id": proposalID, "version": d.Version.Version, "actor": m.UserID,
		})
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "duplicate": duplicate, "proposal": newProjectProposalView(d), "audit_event_hash": audit})
}

func (h *Handler) HandleProjectMembersList(c *gin.Context) {
	self, _, tenant, workspace, _, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	rows, err := h.projectMemory.ListMembers(c.Request.Context(), tenant, workspace)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	type memberView struct {
		UserID      string `json:"user_id"`
		ProjectRole string `json:"project_role"`
		Status      string `json:"status"`
		UpdatedAt   string `json:"updated_at"`
	}
	out := make([]memberView, 0, len(rows))
	for _, r := range rows {
		out = append(out, memberView{UserID: r.UserID, ProjectRole: r.ProjectRole, Status: r.Status, UpdatedAt: formatProjectTime(r.UpdatedAt)})
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "members": out, "self": gin.H{"user_id": self.UserID, "project_role": self.ProjectRole}})
}

type projectMemberAddRequest struct {
	UserID      string `json:"user_id"`
	ProjectRole string `json:"project_role"`
	TenantID    string `json:"tenant_id"`
	WorkspaceID string `json:"workspace_id"`
}

func (h *Handler) HandleProjectMemberAdd(c *gin.Context) {
	var req projectMemberAddRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid member request body")
		return
	}
	m, _, tenant, workspace, role, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if req.TenantID != "" && req.TenantID != tenant || req.WorkspaceID != "" && req.WorkspaceID != workspace {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "tenant or workspace scope cannot be overridden")
		return
	}
	if !canManageProjectMembers(m, role) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "manager role required to manage project members")
		return
	}
	if strings.TrimSpace(req.ProjectRole) == "" {
		req.ProjectRole = memoryproject.RoleMember
	}
	updated, err := h.projectMemory.AddMember(c.Request.Context(), tenant, workspace, m.UserID, strings.TrimSpace(req.UserID), req.ProjectRole)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "member": gin.H{
		"user_id": updated.UserID, "project_role": updated.ProjectRole, "status": updated.Status,
	}})
}

func (h *Handler) HandleProjectMemberRemove(c *gin.Context) {
	var req projectWithdrawRequest
	if err := c.ShouldBindJSON(&req); err != nil && !errors.Is(err, io.EOF) {
		writeCompetitionError(c, http.StatusBadRequest, projectMemoryStage, "invalid remove request body")
		return
	}
	m, _, tenant, workspace, role, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if !canManageProjectMembers(m, role) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "manager role required to remove project members")
		return
	}
	target := strings.TrimSpace(c.Param("user_id"))
	updated, err := h.projectMemory.RemoveMember(c.Request.Context(), tenant, workspace, m.UserID, target, h.redactProjectReason(req.Reason))
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	audit := h.appendRuntimeAudit(c, "project_member_removed", updated.Status, map[string]interface{}{
		"actor": m.UserID, "target_user": updated.UserID, "status": updated.Status,
	})
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "member": gin.H{
		"user_id": updated.UserID, "project_role": updated.ProjectRole, "status": updated.Status,
	}, "audit_event_hash": audit})
}

func (h *Handler) HandleProjectEventsList(c *gin.Context) {
	m, _, tenant, workspace, role, ok := h.requireProjectMember(c)
	if !ok {
		return
	}
	if !canReviewProject(m, role) {
		writeCompetitionError(c, http.StatusForbidden, projectMemoryStage, "reviewer or manager role required to view project audit events")
		return
	}
	rows, err := h.projectMemory.ListEvents(c.Request.Context(), tenant, workspace, 100)
	if err != nil {
		writeProjectStoreError(c, err)
		return
	}
	out := make([]gin.H, 0, len(rows))
	for _, e := range rows {
		out = append(out, gin.H{
			"id": e.ID, "actor_id": e.ActorID, "action": e.Action, "target_id": e.TargetID,
			"version": e.Version, "detail": e.Detail, "created_at": formatProjectTime(e.CreatedAt),
		})
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "trace_id": competitionTraceID(c), "events": out})
}
