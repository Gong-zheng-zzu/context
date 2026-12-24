package api

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"unicode/utf8"

	"github.com/contextkeeper/service/internal/memoryledger"
	"github.com/contextkeeper/service/internal/memoryproject"
	"github.com/contextkeeper/service/internal/store"
	"github.com/gin-gonic/gin"
)

// projectCaller carries only server-verified identity from JWT claims. Tool or
// HTTP request fields never construct this identity.
type projectCaller struct {
	UID         string
	TenantID    string
	WorkspaceID string
	Role        string
}

func callerFromGin(c *gin.Context) projectCaller {
	uid, tenant, workspace, role, ok := projectIdentity(c)
	if !ok {
		return projectCaller{}
	}
	return projectCaller{UID: uid, TenantID: tenant, WorkspaceID: workspace, Role: role}
}

func (h *Handler) requireActiveProjectMemberCore(ctx context.Context, caller projectCaller) (memoryproject.Member, int, string) {
	if h == nil || h.projectMemory == nil {
		return memoryproject.Member{}, http.StatusServiceUnavailable, "project memory store is unavailable"
	}
	m, err := h.projectMemory.EnsureBootstrapMember(ctx, caller.TenantID, caller.WorkspaceID, caller.UID, defaultProjectRole(caller.Role))
	if errors.Is(err, memoryproject.ErrForbidden) {
		return memoryproject.Member{}, http.StatusForbidden, "active project membership required or membership revoked"
	}
	if err != nil {
		return memoryproject.Member{}, http.StatusServiceUnavailable, "project membership could not be verified"
	}
	return m, 0, ""
}

// createProjectProposalCore is shared verbatim by the Web proposal endpoint and
// the MCP submit_experience_draft tool: identical membership, ownership, source
// admission and summary redaction rules.
func (h *Handler) createProjectProposalCore(ctx context.Context, caller projectCaller, req projectProposalRequest) (memoryproject.Detail, int, string) {
	if _, status, msg := h.requireActiveProjectMemberCore(ctx, caller); status != 0 {
		return memoryproject.Detail{}, status, msg
	}
	if projectScopeOverride(req.TenantID, req.WorkspaceID, req.UserID, caller.TenantID, caller.WorkspaceID, caller.UID) {
		return memoryproject.Detail{}, http.StatusForbidden, "tenant, workspace or user scope cannot be overridden"
	}
	req.SourceSessionID = strings.TrimSpace(req.SourceSessionID)
	req.SourceDocID = strings.TrimSpace(req.SourceDocID)
	if req.SourceSessionID == "" || req.SourceDocID == "" {
		return memoryproject.Detail{}, http.StatusBadRequest, "source_session_id and source_doc_id are required"
	}
	if h.memoryLedger == nil {
		return memoryproject.Detail{}, http.StatusServiceUnavailable, "encrypted private memory ledger unavailable"
	}
	if h.securityService == nil {
		return memoryproject.Detail{}, http.StatusServiceUnavailable, "security decision service unavailable; publication refused"
	}
	if h.contextService != nil && h.contextService.SessionStore() != nil {
		if err := verifyExistingSessionOwner(h.contextService.SessionStore(), req.SourceSessionID, caller.UID); err != nil {
			if errors.Is(err, store.ErrSessionOwnerConflict) {
				return memoryproject.Detail{}, http.StatusForbidden, "session is not owned by authenticated user"
			}
			return memoryproject.Detail{}, http.StatusInternalServerError, "session ownership could not be verified"
		}
	}

	scope := memoryledger.Scope{TenantID: caller.TenantID, WorkspaceID: caller.WorkspaceID, UserID: caller.UID, SessionID: req.SourceSessionID}
	h.memoryLedger.Lock()
	rec, getErr := h.memoryLedger.Get(ctx, scope, req.SourceDocID)
	visible := getErr == nil && h.memoryLedger.Visible(ctx, scope, req.SourceDocID, rec.ContentHash)
	h.memoryLedger.Unlock()
	if getErr != nil {
		return memoryproject.Detail{}, http.StatusNotFound, "private source memory not found in authenticated user scope"
	}
	if rec.Decision != "allow" && rec.Decision != "redact" {
		return memoryproject.Detail{}, http.StatusUnprocessableEntity, "source memory decision does not permit publication"
	}
	if rec.State != "approved" || !visible {
		return memoryproject.Detail{}, http.StatusUnprocessableEntity, "source memory must be approved, non-quarantined and not deleted"
	}
	if req.SourceContentHash != "" && req.SourceContentHash != rec.ContentHash {
		return memoryproject.Detail{}, http.StatusConflict, "source content hash does not match the current private record"
	}

	cleanTitle, cleanSummary, redacted, rejectStatus, rejectReason := h.sanitizeProjectSummary(ctx, req.Title, req.Summary, rec.SourceType, rec.SourceID)
	if rejectStatus != 0 {
		return memoryproject.Detail{}, rejectStatus, rejectReason
	}
	d, err := h.projectMemory.CreateProposal(ctx, memoryproject.Proposal{
		TenantID: caller.TenantID, WorkspaceID: caller.WorkspaceID, AuthorID: caller.UID,
		SourceDocID: req.SourceDocID, SourceSessionID: req.SourceSessionID,
		SourceContentHash: rec.ContentHash, SourceVersion: 1, Visibility: "workspace",
	}, cleanTitle, cleanSummary, redacted)
	if err != nil {
		status, msg := projectStoreErrorCode(err)
		return memoryproject.Detail{}, status, msg
	}
	return d, 0, ""
}

// searchProjectMemoryCore enforces active membership and live source visibility
// for both Web search and MCP query_project_experience.
func (h *Handler) searchProjectMemoryCore(ctx context.Context, caller projectCaller, req projectSearchRequest) ([]projectSearchItem, int, string) {
	if _, status, msg := h.requireActiveProjectMemberCore(ctx, caller); status != 0 {
		return nil, status, msg
	}
	if projectScopeOverride(req.TenantID, req.WorkspaceID, "", caller.TenantID, caller.WorkspaceID, caller.UID) {
		return nil, http.StatusForbidden, "tenant or workspace scope cannot be overridden"
	}
	req.Query = strings.TrimSpace(req.Query)
	if req.Query == "" || utf8.RuneCountInString(req.Query) > 512 {
		return nil, http.StatusBadRequest, "non-empty query up to 512 characters is required"
	}
	if h.memoryLedger == nil {
		return nil, http.StatusServiceUnavailable, "private source authority unavailable; shared search refused"
	}
	limit := req.Limit
	if limit <= 0 || limit > 50 {
		limit = 10
	}
	details, err := h.projectMemory.SearchPublished(ctx, caller.TenantID, caller.WorkspaceID, req.Query, 50)
	if err != nil {
		status, msg := projectStoreErrorCode(err)
		return nil, status, msg
	}
	items := make([]projectSearchItem, 0, limit)
	for _, d := range details {
		if _, visible := h.sourceRecordVisible(ctx, d.Proposal); !visible {
			_, _, _ = h.projectMemory.WithdrawProposal(ctx, caller.TenantID, caller.WorkspaceID, d.Proposal.ProposalID, "system", "source_private_memory_revoked_or_deleted")
			continue
		}
		items = append(items, newProjectSearchItem(d))
		if len(items) >= limit {
			break
		}
	}
	return items, 0, ""
}
