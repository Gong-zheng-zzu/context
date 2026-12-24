package api

import (
	"encoding/json"
	"net/http"
	"sort"
	"strings"

	"github.com/gin-gonic/gin"
)

const (
	projectMCPPath        = "/api/v1/mcp/project-memory"
	projectMCPTransport   = "mcp_streamable_http"
	toolQueryExperience   = "query_project_experience"
	toolSubmitDraft       = "submit_experience_draft"
	projectMCPProtocolVer = "2024-11-05"
)

// RegisterProjectMemoryMCPRoutes mounts the restricted project-memory MCP
// endpoint on a route group that already enforces JWTAuth and rate limiting.
// It deliberately does NOT share the legacy /mcp dispatcher, which exposes
// session conversation tools and accepts client-supplied userId arguments.
func (h *Handler) RegisterProjectMemoryMCPRoutes(group *gin.RouterGroup) {
	group.POST("/v1/mcp/project-memory", h.HandleProjectMemoryMCP)
	group.GET("/v1/mcp/project-memory", h.HandleProjectMemoryMCPCapabilities)
	group.GET("/v1/mcp/project-memory/stats", h.HandleProjectMemoryMCPStats)
}

func projectMCPToolDefinitions() []gin.H {
	obj := func(props gin.H, required []string) gin.H {
		return gin.H{"type": "object", "properties": props, "required": required, "additionalProperties": false}
	}
	str := func(desc string, maxLen int) gin.H {
		return gin.H{"type": "string", "description": desc, "maxLength": maxLen}
	}
	return []gin.H{
		{
			"name":        toolQueryExperience,
			"description": "查询当前登录成员所在项目已审核发布的共享经验摘要。仅返回脱敏后的标题、摘要、来源编号和版本，不返回私人会话原文。",
			"annotations": gin.H{"readOnlyHint": true, "idempotentHint": true, "openWorldHint": false, "destructiveHint": false},
			"inputSchema": obj(gin.H{
				"query":        str("检索关键词，如 DEV-42 登录 404", 512),
				"limit":        gin.H{"type": "integer", "minimum": 1, "maximum": 20, "description": "返回条数上限"},
				"workspace_id": str("可选工作区提示；若提供必须与登录 JWT 工作区一致", 128),
			}, []string{"query"}),
		},
		{
			"name":        toolSubmitDraft,
			"description": "从本人已批准且未隔离的私有记忆记录提交共享摘要草稿（手工填写标题与摘要）。草稿仅进入待审核状态，审批与发布只能在 Web 端完成。",
			"annotations": gin.H{"readOnlyHint": false, "idempotentHint": false, "openWorldHint": false, "destructiveHint": false},
			"inputSchema": obj(gin.H{
				"source_session_id":   str("本人私有记录所在会话ID（服务端校验归属）", 256),
				"source_doc_id":       str("本人私有记录编号", 256),
				"title":               str("手工摘要标题（最长200字符）", 200),
				"summary":             str("手工摘要正文（最长8192字符，服务端重新检测脱敏）", 8192),
				"source_content_hash": str("可选：来源私有记录内容哈希，用于版本校验", 128),
				"workspace_id":        str("可选工作区提示；若提供必须与登录 JWT 工作区一致", 128),
			}, []string{"source_session_id", "source_doc_id", "title", "summary"}),
		},
	}
}

func (h *Handler) HandleProjectMemoryMCPCapabilities(c *gin.Context) {
	if _, _, _, _, ok := projectIdentity(c); !ok {
		return
	}
	c.JSON(http.StatusOK, gin.H{
		"transport": projectMCPTransport, "protocolVersion": projectMCPProtocolVer,
		"endpoint": projectMCPPath, "serverInfo": gin.H{"name": "yian-project-memory", "version": "1.0.0"},
		"tools": projectMCPToolDefinitions(), "count": 2,
		"boundaries": gin.H{
			"identity_source": "server_verified_jwt", "approvals_on_web_only": true, "member_management_on_web_only": true,
			"raw_private_content_returned": false,
		},
	})
}

func (h *Handler) recordProjectMCPTool(tool string, ok bool) {
	h.projectMCPMu.Lock()
	defer h.projectMCPMu.Unlock()
	if h.projectMCPCalls == nil {
		h.projectMCPCalls = map[string]int{}
		h.projectMCPDenied = map[string]int{}
	}
	h.projectMCPCalls[tool]++
	if !ok {
		h.projectMCPDenied[tool]++
	}
}

func (h *Handler) HandleProjectMemoryMCPStats(c *gin.Context) {
	if _, _, _, _, ok := projectIdentity(c); !ok {
		return
	}
	h.projectMCPMu.Lock()
	defer h.projectMCPMu.Unlock()
	tools := gin.H{}
	for _, name := range []string{toolQueryExperience, toolSubmitDraft} {
		tools[name] = gin.H{"calls": h.projectMCPCalls[name], "succeeded": h.projectMCPCalls[name] - h.projectMCPDenied[name], "denied": h.projectMCPDenied[name]}
	}
	c.JSON(http.StatusOK, gin.H{"success": true, "transport": projectMCPTransport, "endpoint": projectMCPPath, "tools": tools})
}

func mcpJSONError(c *gin.Context, id interface{}, code int, message string) {
	c.JSON(http.StatusOK, gin.H{"jsonrpc": "2.0", "id": id, "error": gin.H{"code": code, "message": message}})
}

func writeMCPToolResponse(c *gin.Context, id interface{}, payload interface{}, isError bool) {
	b, err := json.Marshal(payload)
	if err != nil {
		b = []byte(`{"error":"result serialization failed"}`)
	}
	res := gin.H{"content": []gin.H{{"type": "text", "text": string(b)}}, "isError": isError}
	var obj map[string]interface{}
	if json.Unmarshal(b, &obj) == nil {
		res["structuredContent"] = obj
	}
	c.JSON(http.StatusOK, gin.H{"jsonrpc": "2.0", "id": id, "result": res})
}

func unknownToolArgKeys(args map[string]interface{}, allowed ...string) []string {
	set := make(map[string]bool, len(allowed))
	for _, k := range allowed {
		set[k] = true
	}
	var bad []string
	for k := range args {
		if !set[k] {
			bad = append(bad, k)
		}
	}
	sort.Strings(bad)
	return bad
}

func toolArgString(args map[string]interface{}, key string) (string, bool) {
	v, exists := args[key]
	if !exists {
		return "", true
	}
	s, ok := v.(string)
	return s, ok
}

func (h *Handler) HandleProjectMemoryMCP(c *gin.Context) {
	caller := callerFromGin(c)
	if caller.UID == "" {
		writeCompetitionError(c, http.StatusUnauthorized, "project_memory_mcp", "authentication required")
		return
	}
	var req struct {
		JSONRPC string                 `json:"jsonrpc"`
		ID      interface{}            `json:"id"`
		Method  string                 `json:"method"`
		Params  map[string]interface{} `json:"params"`
	}
	if err := c.ShouldBindJSON(&req); err != nil {
		mcpJSONError(c, nil, -32700, "parse error")
		return
	}
	if req.JSONRPC != "2.0" {
		mcpJSONError(c, req.ID, -32600, "jsonrpc version must be 2.0")
		return
	}
	// Notifications receive 202 Accepted with an empty body per Streamable HTTP.
	if strings.HasPrefix(req.Method, "notifications/") {
		c.Status(http.StatusAccepted)
		return
	}
	switch req.Method {
	case "initialize":
		c.JSON(http.StatusOK, gin.H{"jsonrpc": "2.0", "id": req.ID, "result": gin.H{
			"protocolVersion": projectMCPProtocolVer,
			"capabilities":    gin.H{"tools": gin.H{"listChanged": false}},
			"serverInfo":      gin.H{"name": "yian-project-memory", "version": "1.0.0"},
			"instructions":    "项目共享记忆仅开放两个工具：query_project_experience（只读查询同项目已审核发布的经验摘要）与 submit_experience_draft（提交待审草稿，需 Web 审核后才可检索）。遇到登录报错或接口路径变更等问题时，先用 query_project_experience 查询项目共享经验再修改代码。身份取登录 JWT，不支持也不接受 user_id 或 tenant_id 参数覆盖；审批与成员管理只能在 Web 端完成。",
		}})
		return
	case "ping":
		c.JSON(http.StatusOK, gin.H{"jsonrpc": "2.0", "id": req.ID, "result": gin.H{}})
		return
	case "tools/list":
		c.JSON(http.StatusOK, gin.H{"jsonrpc": "2.0", "id": req.ID, "result": gin.H{"tools": projectMCPToolDefinitions()}})
		return
	case "tools/call":
	default:
		mcpJSONError(c, req.ID, -32601, "method not found")
		return
	}

	toolName, _ := req.Params["name"].(string)
	args, _ := req.Params["arguments"].(map[string]interface{})
	if args == nil {
		args = map[string]interface{}{}
	}

	switch toolName {
	case toolQueryExperience:
		bad := unknownToolArgKeys(args, "query", "limit", "workspace_id")
		wsHint, wsOK := toolArgString(args, "workspace_id")
		query, qOK := toolArgString(args, "query")
		limit := 10
		if lv, exists := args["limit"]; exists {
			if f, ok := lv.(float64); ok {
				limit = int(f)
			} else {
				qOK = false
			}
		}
		switch {
		case len(bad) > 0 || !wsOK || !qOK:
			msg := "invalid or unsupported tool arguments"
			if len(bad) > 0 {
				msg = "unsupported arguments on this tool: " + strings.Join(bad, ", ")
			}
			h.recordProjectMCPTool(toolName, false)
			h.appendRuntimeAudit(c, "mcp_project_memory_tool", "denied", map[string]interface{}{"tool": toolName, "transport": projectMCPTransport})
			writeMCPToolResponse(c, req.ID, gin.H{"success": false, "status_code": http.StatusBadRequest, "error": msg, "transport": projectMCPTransport}, true)
			return
		case wsHint != "" && wsHint != caller.WorkspaceID:
			h.recordProjectMCPTool(toolName, false)
			h.appendRuntimeAudit(c, "mcp_project_memory_tool", "denied", map[string]interface{}{"tool": toolName, "transport": projectMCPTransport})
			writeMCPToolResponse(c, req.ID, gin.H{"success": false, "status_code": http.StatusForbidden, "error": "workspace_id does not match authenticated workspace membership", "transport": projectMCPTransport}, true)
			return
		}
		items, status, msg := h.searchProjectMemoryCore(c.Request.Context(), caller, projectSearchRequest{
			Query: query, Limit: limit, WorkspaceID: wsHint,
		})
		if status != 0 {
			h.recordProjectMCPTool(toolName, false)
			h.appendRuntimeAudit(c, "mcp_project_memory_tool", "denied", map[string]interface{}{"tool": toolName, "transport": projectMCPTransport, "reason_code": status})
			writeMCPToolResponse(c, req.ID, gin.H{"success": false, "status_code": status, "error": msg, "transport": projectMCPTransport}, true)
			return
		}
		h.recordProjectMCPTool(toolName, true)
		h.appendRuntimeAudit(c, "mcp_project_memory_tool", "completed", map[string]interface{}{"tool": toolName, "transport": projectMCPTransport, "result_count": len(items)})
		writeMCPToolResponse(c, req.ID, gin.H{
			"success": true, "query": strings.TrimSpace(query), "count": len(items), "results": items,
			"transport": projectMCPTransport, "retrieval_path": "mcp", "workspace_id": caller.WorkspaceID,
			"visibility_scope": "workspace_published_only",
		}, false)

	case toolSubmitDraft:
		bad := unknownToolArgKeys(args, "source_session_id", "source_doc_id", "title", "summary", "workspace_id", "source_content_hash")
		wsHint, wsOK := toolArgString(args, "workspace_id")
		sessID, sOK := toolArgString(args, "source_session_id")
		docID, dOK := toolArgString(args, "source_doc_id")
		title, tOK := toolArgString(args, "title")
		summary, mOK := toolArgString(args, "summary")
		hash, hOK := toolArgString(args, "source_content_hash")
		if len(bad) > 0 || !wsOK || !sOK || !dOK || !tOK || !mOK || !hOK {
			msg := "invalid or unsupported tool arguments"
			if len(bad) > 0 {
				msg = "unsupported arguments on this tool: " + strings.Join(bad, ", ")
			}
			h.recordProjectMCPTool(toolName, false)
			h.appendRuntimeAudit(c, "mcp_project_memory_tool", "denied", map[string]interface{}{"tool": toolName, "transport": projectMCPTransport})
			writeMCPToolResponse(c, req.ID, gin.H{"success": false, "status_code": http.StatusBadRequest, "error": msg, "transport": projectMCPTransport}, true)
			return
		}
		if wsHint != "" && wsHint != caller.WorkspaceID {
			h.recordProjectMCPTool(toolName, false)
			writeMCPToolResponse(c, req.ID, gin.H{"success": false, "status_code": http.StatusForbidden, "error": "workspace_id does not match authenticated workspace membership", "transport": projectMCPTransport}, true)
			return
		}
		d, status, msg := h.createProjectProposalCore(c.Request.Context(), caller, projectProposalRequest{
			SourceSessionID: sessID, SourceDocID: docID, Title: title, Summary: summary, SourceContentHash: hash,
		})
		if status != 0 {
			h.recordProjectMCPTool(toolName, false)
			h.appendRuntimeAudit(c, "mcp_project_memory_tool", "denied", map[string]interface{}{"tool": toolName, "transport": projectMCPTransport, "reason_code": status})
			writeMCPToolResponse(c, req.ID, gin.H{"success": false, "status_code": status, "error": msg, "transport": projectMCPTransport}, true)
			return
		}
		h.recordProjectMCPTool(toolName, true)
		h.appendRuntimeAudit(c, "mcp_project_memory_tool", "completed", map[string]interface{}{"tool": toolName, "transport": projectMCPTransport, "proposal_id": d.Proposal.ProposalID, "version": 1})
		writeMCPToolResponse(c, req.ID, gin.H{
			"success": true, "proposal": newProjectProposalView(d), "transport": projectMCPTransport,
			"publication_status": "pending_review_requires_web_review",
		}, false)

	default:
		// Approvals, withdrawals, member management and legacy context/conversation
		// tools are not routable here at all.
		mcpJSONError(c, req.ID, -32602, "tool is not available on this project-memory MCP endpoint")
	}
}
