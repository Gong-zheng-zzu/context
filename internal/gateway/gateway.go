package gateway

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/security"
)

const PolicyVersion = "enterprise-agent-gateway-v1"

var ErrDisabled = errors.New("agent gateway is disabled")
var ErrProviderNotAllowed = errors.New("provider or model is not allowed by server policy")
var ErrToolNotAllowed = errors.New("tool is not allowed by server policy")
var ErrThreatBlocked = errors.New("request blocked by agent memory threat policy")

type ProviderConfig struct {
	Name          string
	Kind          string
	BaseURL       string
	APIKey        string
	AllowedModels map[string]struct{}
	Enabled       bool
}

type Config struct {
	Enabled         bool
	DefaultProvider string
	MaxMessageBytes int
	Timeout         time.Duration
	Providers       map[string]ProviderConfig
	AllowedTools    map[string]struct{}
	SemanticMasking bool
}

type Gateway struct {
	config   Config
	client   *http.Client
	detector *security.Detector
	proxy    *CredentialProxy
}

func (g *Gateway) Proxy() *CredentialProxy { return g.proxy }

func New(config Config, client *http.Client) (*Gateway, error) {
	if config.MaxMessageBytes <= 0 || config.MaxMessageBytes > 1<<20 {
		config.MaxMessageBytes = 256 << 10
	}
	if config.Timeout <= 0 || config.Timeout > 120*time.Second {
		config.Timeout = 60 * time.Second
	}
	if config.Providers == nil {
		config.Providers = map[string]ProviderConfig{}
	}
	if config.AllowedTools == nil {
		config.AllowedTools = map[string]struct{}{}
	}
	for name, provider := range config.Providers {
		if provider.Name == "" {
			provider.Name = name
		}
		provider.Name = strings.ToLower(strings.TrimSpace(provider.Name))
		provider.Kind = strings.ToLower(strings.TrimSpace(provider.Kind))
		if provider.Kind == "" {
			return nil, fmt.Errorf("provider %q has no kind", name)
		}
		if provider.BaseURL != "" {
			u, err := url.Parse(provider.BaseURL)
			if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
				return nil, fmt.Errorf("provider %q has invalid base URL", name)
			}
		}
		config.Providers[name] = provider
	}
	if client == nil {
		client = &http.Client{Timeout: config.Timeout, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	}
	return &Gateway{config: config, client: client, detector: security.NewDetector(), proxy: NewCredentialProxy()}, nil
}

func NewFromEnv() (*Gateway, error) {
	config := Config{
		Enabled:         getBoolEnv("AGENT_GATEWAY_ENABLED", false),
		DefaultProvider: strings.ToLower(strings.TrimSpace(os.Getenv("AGENT_GATEWAY_DEFAULT_PROVIDER"))),
		MaxMessageBytes: getIntEnv("AGENT_GATEWAY_MAX_MESSAGE_BYTES", 256<<10),
		Timeout:         getDurationEnv("AGENT_GATEWAY_TIMEOUT", 60*time.Second),
		Providers:       map[string]ProviderConfig{},
		AllowedTools:    parseToolNames(os.Getenv("AGENT_GATEWAY_ALLOWED_TOOLS")),
		SemanticMasking: getBoolEnv("AGENT_GATEWAY_SEMANTIC_MASKING", true),
	}
	addProvider(&config, "openai", "openai_compatible", os.Getenv("OPENAI_BASE_URL"), os.Getenv("OPENAI_API_KEY"), os.Getenv("AGENT_GATEWAY_OPENAI_MODELS"))
	addProvider(&config, "anthropic", "anthropic", os.Getenv("ANTHROPIC_BASE_URL"), os.Getenv("ANTHROPIC_API_KEY"), os.Getenv("AGENT_GATEWAY_ANTHROPIC_MODELS"))
	addProvider(&config, "ollama", "ollama", os.Getenv("OLLAMA_HOST"), "", os.Getenv("AGENT_GATEWAY_OLLAMA_MODELS"))
	if config.DefaultProvider == "" {
		config.DefaultProvider = "ollama"
	}
	return New(config, nil)
}

func addProvider(config *Config, name, kind, baseURL, key, models string) {
	if baseURL == "" {
		if kind == "openai_compatible" && name == "openai" {
			baseURL = "https://api.openai.com"
		}
		if kind == "anthropic" {
			baseURL = "https://api.anthropic.com"
		}
		if kind == "ollama" {
			baseURL = "http://127.0.0.1:11434"
		}
	}
	allowed := map[string]struct{}{}
	for _, model := range strings.Split(models, ",") {
		if strings.TrimSpace(model) != "" {
			allowed[strings.TrimSpace(model)] = struct{}{}
		}
	}
	config.Providers[name] = ProviderConfig{Name: name, Kind: kind, BaseURL: baseURL, APIKey: key, AllowedModels: allowed, Enabled: key != "" || kind == "ollama"}
}

func (g *Gateway) Status() StatusResponse {
	response := StatusResponse{Enabled: g != nil && g.config.Enabled, PolicyVersion: PolicyVersion, GeneratedAt: time.Now().UTC()}
	if g == nil {
		return response
	}
	names := make([]string, 0, len(g.config.Providers))
	for name := range g.config.Providers {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		p := g.config.Providers[name]
		models := make([]string, 0, len(p.AllowedModels))
		for model := range p.AllowedModels {
			models = append(models, model)
		}
		sort.Strings(models)
		status := ProviderStatus{Name: name, Kind: p.Kind, Enabled: p.Enabled && g.config.Enabled, Configured: p.APIKey != "" || p.Kind == "ollama", AllowedModels: models}
		if u, err := url.Parse(p.BaseURL); err == nil {
			status.EndpointHost = u.Host
		}
		if !status.Enabled {
			status.Reason = "disabled_by_server_policy"
		} else if len(models) == 0 {
			status.Reason = "no_server_model_allowlist"
		}
		response.Providers = append(response.Providers, status)
	}
	return response
}

func (g *Gateway) Complete(ctx context.Context, req ChatRequest) (ChatResponse, error) {
	started := time.Now()
	response := ChatResponse{Success: false, Decision: "deny", PolicyVersion: PolicyVersion, ProviderStatus: "not_run"}
	if g == nil || !g.config.Enabled {
		response.DegradedReason = "gateway_disabled"
		return response, ErrDisabled
	}
	if len(req.Messages) == 0 {
		response.DegradedReason = "messages_required"
		return response, errors.New("messages are required")
	}
	if len(req.Tools) > 32 {
		response.DegradedReason = "tool_allowlist_too_large"
		return response, errors.New("too many tool intents")
	}
	for _, tool := range req.Tools {
		if _, ok := g.config.AllowedTools[strings.TrimSpace(tool.Name)]; !ok {
			response.DegradedReason = "tool_not_allowed"
			return response, ErrToolNotAllowed
		}
	}
	var input strings.Builder
	for _, message := range req.Messages {
		if !validRole(message.Role) || message.Content == "" {
			response.DegradedReason = "invalid_message"
			return response, errors.New("invalid message")
		}
		input.WriteString(message.Role)
		input.WriteByte(':')
		input.WriteString(message.Content)
		input.WriteByte('\n')
	}
	if input.Len() > g.config.MaxMessageBytes {
		response.DegradedReason = "message_limit"
		return response, errors.New("message payload exceeds policy limit")
	}
	provider, model, err := g.selectProvider(req.Provider, req.Model)
	if err != nil {
		response.DegradedReason = "provider_not_allowed"
		return response, err
	}
	response.Provider, response.Model, response.ProviderStatus = provider.Name, model, "configured"
	threats := security.DetectAgentMemoryThreats(input.String())
	response.Threats = make([]ThreatEvidence, 0, len(threats))
	for _, threat := range threats {
		response.Threats = append(response.Threats, ThreatEvidence{Type: threat.Type, Decision: threat.Decision, Confidence: threat.Confidence, Evidence: threat.Evidence, ReviewRequired: threat.ReviewRequired})
	}
	if len(threats) > 0 {
		response.ProviderStatus = "blocked_before_upstream"
		response.DegradedReason = "agent_memory_threat"
		response.LatencyMS = elapsed(started)
		return response, ErrThreatBlocked
	}
	redactedMessages, sensitiveTypes, redacted := g.maskMessages(req.SessionID, req.Messages)
	response.Redacted, response.SensitiveTypes = redacted, sensitiveTypes
	content, toolCalls, requestID, err := g.callProvider(ctx, provider, model, redactedMessages, req)
	if err != nil {
		response.ProviderStatus = "upstream_failed"
		response.DegradedReason = "upstream_request_failed"
		response.LatencyMS = elapsed(started)
		return response, err
	}
	output, outputTypes := g.detector.DetectAndRedact(content)
	if len(outputTypes) > 0 {
		response.Redacted = true
		response.SensitiveTypes = mergeTypes(response.SensitiveTypes, outputTypes)
	}
	response.Decision, response.Success, response.Content, response.ToolCalls = "allow", true, output, toolCalls
	for _, call := range response.ToolCalls {
		call.ApprovalRequired, call.Executed = true, false
	}
	if len(response.ToolCalls) == 0 {
		for _, tool := range req.Tools {
			response.ToolCalls = append(response.ToolCalls, ToolCall{Name: tool.Name, Origin: "declared_tool", ApprovalRequired: true, Executed: false})
		}
	}
	response.ToolApprovalNeeded = len(response.ToolCalls) > 0
	response.UpstreamRequestID = requestID
	response.ProviderStatus = "completed"
	response.LatencyMS = elapsed(started)
	return response, nil
}

func (g *Gateway) selectProvider(name, model string) (ProviderConfig, string, error) {
	name = strings.ToLower(strings.TrimSpace(name))
	if name == "" {
		name = g.config.DefaultProvider
	}
	p, ok := g.config.Providers[name]
	if !ok || !p.Enabled || !g.config.Enabled {
		return ProviderConfig{}, "", ErrProviderNotAllowed
	}
	model = strings.TrimSpace(model)
	if model == "" {
		if len(p.AllowedModels) == 1 {
			for item := range p.AllowedModels {
				model = item
			}
		}
	}
	if model == "" {
		return ProviderConfig{}, "", ErrProviderNotAllowed
	}
	if _, ok := p.AllowedModels[model]; !ok {
		return ProviderConfig{}, "", ErrProviderNotAllowed
	}
	return p, model, nil
}

// maskMessages masks sensitive values before they enter the model context. With
// semantic masking enabled, values become session-stable placeholders so the
// agent can still reason and emit tool intents referencing them.
func (g *Gateway) maskMessages(sessionID string, messages []Message) ([]Message, []string, bool) {
	if !g.config.SemanticMasking || g.proxy == nil {
		return g.redactMessages(messages)
	}
	result := make([]Message, len(messages))
	types := []string{}
	changed := false
	seen := map[string]struct{}{}
	for i, message := range messages {
		result[i] = message
		masked, secretTypes := g.proxy.MaskSecrets(sessionID, message.Content)
		redacted, infos := g.detector.DetectAndRedact(masked)
		result[i].Content = redacted
		if redacted != message.Content || len(secretTypes) > 0 {
			changed = true
		}
		for _, name := range secretTypes {
			if _, ok := seen[name]; !ok {
				seen[name] = struct{}{}
				types = append(types, name)
			}
		}
		types = mergeTypes(types, infos)
	}
	return result, types, changed
}

func (g *Gateway) redactMessages(messages []Message) ([]Message, []string, bool) {
	result := make([]Message, len(messages))
	types := []string{}
	changed := false
	seen := map[string]struct{}{}
	for i, message := range messages {
		result[i] = message
		redacted, infos := g.detector.DetectAndRedact(message.Content)
		result[i].Content = redacted
		if redacted != message.Content {
			changed = true
		}
		for _, info := range infos {
			name := string(info.Type)
			if _, ok := seen[name]; !ok {
				seen[name] = struct{}{}
				types = append(types, name)
			}
		}
	}
	return result, types, changed
}

func mergeTypes(existing []string, infos []security.SensitiveInfo) []string {
	seen := map[string]struct{}{}
	for _, item := range existing {
		seen[item] = struct{}{}
	}
	for _, info := range infos {
		name := string(info.Type)
		if _, ok := seen[name]; !ok {
			existing = append(existing, name)
			seen[name] = struct{}{}
		}
	}
	return existing
}
func validRole(role string) bool {
	switch role {
	case "system", "user", "assistant", "tool":
		return true
	default:
		return false
	}
}
func elapsed(start time.Time) float64 { return float64(time.Since(start).Microseconds()) / 1000 }
func getBoolEnv(key string, fallback bool) bool {
	value, ok := os.LookupEnv(key)
	if !ok {
		return fallback
	}
	switch strings.ToLower(strings.TrimSpace(value)) {
	case "1", "true", "yes", "on":
		return true
	case "0", "false", "no", "off":
		return false
	default:
		return fallback
	}
}
func getIntEnv(key string, fallback int) int {
	value := strings.TrimSpace(os.Getenv(key))
	if value == "" {
		return fallback
	}
	var parsed int
	if _, err := fmt.Sscanf(value, "%d", &parsed); err != nil {
		return fallback
	}
	return parsed
}
func getDurationEnv(key string, fallback time.Duration) time.Duration {
	value := strings.TrimSpace(os.Getenv(key))
	if value == "" {
		return fallback
	}
	parsed, err := time.ParseDuration(value)
	if err != nil {
		return fallback
	}
	return parsed
}
// parseToolNames accepts both "read_project_file" and "read_project_file:medium"
// so one env var can configure both gateway allowlist and approval risk levels.
func parseToolNames(value string) map[string]struct{} {
	result := map[string]struct{}{}
	for _, item := range strings.Split(value, ",") {
		name := strings.TrimSpace(strings.SplitN(item, ":", 2)[0])
		if name != "" {
			result[name] = struct{}{}
		}
	}
	return result
}

func parseCSVSet(value string) map[string]struct{} {
	result := map[string]struct{}{}
	for _, item := range strings.Split(value, ",") {
		item = strings.TrimSpace(item)
		if item != "" {
			result[item] = struct{}{}
		}
	}
	return result
}
func sha256Hex(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

type openAIToolFunction struct {
	Name        string                 `json:"name"`
	Description string                 `json:"description,omitempty"`
	Parameters  map[string]interface{} `json:"parameters"`
}

type openAIToolSpec struct {
	Type     string             `json:"type"`
	Function openAIToolFunction `json:"function"`
}

func openAIToolSpecs(tools []ToolSpec) []openAIToolSpec {
	result := make([]openAIToolSpec, 0, len(tools))
	for _, tool := range tools {
		params := tool.Parameters
		if params == nil {
			params = map[string]interface{}{"type": "object", "properties": map[string]interface{}{}}
		}
		result = append(result, openAIToolSpec{Type: "function", Function: openAIToolFunction{Name: tool.Name, Description: tool.Description, Parameters: params}})
	}
	return result
}

type openAIRequest struct {
	Model       string          `json:"model"`
	Messages    []Message       `json:"messages"`
	MaxTokens   int             `json:"max_tokens,omitempty"`
	Temperature *float64        `json:"temperature,omitempty"`
	Tools       []openAIToolSpec `json:"tools,omitempty"`
	Stream      bool            `json:"stream"`
}
type openAIToolCallPayload struct {
	ID       string `json:"id"`
	Type     string `json:"type"`
	Function struct {
		Name      string `json:"name"`
		Arguments string `json:"arguments"`
	} `json:"function"`
}
type openAIResponse struct {
	ID      string `json:"id"`
	Choices []struct {
		Message struct {
			Content   string                  `json:"content"`
			ToolCalls []openAIToolCallPayload `json:"tool_calls"`
		} `json:"message"`
	} `json:"choices"`
}
type anthropicToolSpec struct {
	Name        string                 `json:"name"`
	Description string                 `json:"description,omitempty"`
	InputSchema map[string]interface{} `json:"input_schema"`
}
type anthropicRequest struct {
	Model       string              `json:"model"`
	System      string              `json:"system,omitempty"`
	Messages    []Message           `json:"messages"`
	Tools       []anthropicToolSpec `json:"tools,omitempty"`
	MaxTokens   int                 `json:"max_tokens"`
	Temperature *float64            `json:"temperature,omitempty"`
	Stream      bool                `json:"stream"`
}
type anthropicResponse struct {
	ID      string `json:"id"`
	Content []struct {
		Type  string          `json:"type"`
		Text  string          `json:"text"`
		ID    string          `json:"id"`
		Name  string          `json:"name"`
		Input json.RawMessage `json:"input"`
	} `json:"content"`
}
type ollamaToolCall struct {
	Function struct {
		Name      string          `json:"name"`
		Arguments json.RawMessage `json:"arguments"`
	} `json:"function"`
}
type ollamaResponse struct {
	Model   string `json:"model"`
	Message struct {
		Content   string            `json:"content"`
		ToolCalls []ollamaToolCall  `json:"tool_calls"`
	} `json:"message"`
}

func rawArgsString(raw json.RawMessage) string {
	if len(raw) == 0 {
		return "{}"
	}
	var s string
	if err := json.Unmarshal(raw, &s); err == nil {
		if s == "" {
			return "{}"
		}
		return s
	}
	return string(raw)
}

func (g *Gateway) callProvider(ctx context.Context, provider ProviderConfig, model string, messages []Message, req ChatRequest) (string, []ToolCall, string, error) {
	endpoint, payload, headers, err := buildProviderRequest(provider, model, messages, req)
	if err != nil {
		return "", nil, "", err
	}
	body, _ := json.Marshal(payload)
	requestCtx, cancel := context.WithTimeout(ctx, g.config.Timeout)
	defer cancel()
	httpRequest, err := http.NewRequestWithContext(requestCtx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return "", nil, "", err
	}
	httpRequest.Header.Set("Content-Type", "application/json")
	for key, value := range headers {
		httpRequest.Header.Set(key, value)
	}
	response, err := g.client.Do(httpRequest)
	if err != nil {
		return "", nil, "", err
	}
	defer response.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(response.Body, 4<<20))
	if response.StatusCode < 200 || response.StatusCode >= 300 {
		return "", nil, "", fmt.Errorf("provider returned status %d", response.StatusCode)
	}
	return parseProviderResponse(provider.Kind, raw)
}

func buildProviderRequest(provider ProviderConfig, model string, messages []Message, req ChatRequest) (string, any, map[string]string, error) {
	base := strings.TrimRight(provider.BaseURL, "/")
	headers := map[string]string{}
	if provider.APIKey != "" {
		headers["Authorization"] = "Bearer " + provider.APIKey
	}
	switch provider.Kind {
	case "openai_compatible":
		return base + "/v1/chat/completions", openAIRequest{Model: model, Messages: messages, MaxTokens: req.MaxTokens, Temperature: req.Temperature, Tools: openAIToolSpecs(req.Tools), Stream: false}, headers, nil
	case "anthropic":
		system := ""
		nonSystem := make([]Message, 0, len(messages))
		for _, message := range messages {
			if message.Role == "system" {
				system = message.Content
			} else {
				nonSystem = append(nonSystem, message)
			}
		}
		if provider.APIKey != "" {
			delete(headers, "Authorization")
			headers["x-api-key"] = provider.APIKey
		}
		headers["anthropic-version"] = "2023-06-01"
		max := req.MaxTokens
		if max <= 0 {
			max = 1024
		}
		tools := make([]anthropicToolSpec, 0, len(req.Tools))
		for _, tool := range req.Tools {
			schema := tool.Parameters
			if schema == nil {
				schema = map[string]interface{}{"type": "object", "properties": map[string]interface{}{}}
			}
			tools = append(tools, anthropicToolSpec{Name: tool.Name, Description: tool.Description, InputSchema: schema})
		}
		return base + "/v1/messages", anthropicRequest{Model: model, System: system, Messages: nonSystem, Tools: tools, MaxTokens: max, Temperature: req.Temperature, Stream: false}, headers, nil
	case "ollama":
		delete(headers, "Authorization")
		return base + "/api/chat", openAIRequest{Model: model, Messages: messages, MaxTokens: req.MaxTokens, Temperature: req.Temperature, Tools: openAIToolSpecs(req.Tools), Stream: false}, headers, nil
	default:
		return "", nil, nil, fmt.Errorf("unsupported provider kind")
	}
}

func parseProviderResponse(kind string, raw []byte) (string, []ToolCall, string, error) {
	switch kind {
	case "openai_compatible":
		var response openAIResponse
		if err := json.Unmarshal(raw, &response); err != nil || len(response.Choices) == 0 {
			return "", nil, "", errors.New("invalid openai-compatible response")
		}
		var calls []ToolCall
		for _, tc := range response.Choices[0].Message.ToolCalls {
			args := tc.Function.Arguments
			if args == "" {
				args = "{}"
			}
			calls = append(calls, ToolCall{ID: tc.ID, Name: tc.Function.Name, ArgumentsJSON: args, Origin: "provider_tool_call", ApprovalRequired: true, Executed: false})
		}
		return response.Choices[0].Message.Content, calls, response.ID, nil
	case "anthropic":
		var response anthropicResponse
		if err := json.Unmarshal(raw, &response); err != nil {
			return "", nil, "", errors.New("invalid anthropic response")
		}
		var content strings.Builder
		var calls []ToolCall
		for _, item := range response.Content {
			if item.Type == "text" {
				content.WriteString(item.Text)
			}
			if item.Type == "tool_use" && item.Name != "" {
				calls = append(calls, ToolCall{ID: item.ID, Name: item.Name, ArgumentsJSON: rawArgsString(item.Input), Origin: "provider_tool_call", ApprovalRequired: true, Executed: false})
			}
		}
		return content.String(), calls, response.ID, nil
	case "ollama":
		var response ollamaResponse
		if err := json.Unmarshal(raw, &response); err != nil {
			return "", nil, "", errors.New("invalid ollama response")
		}
		var calls []ToolCall
		for _, tc := range response.Message.ToolCalls {
			calls = append(calls, ToolCall{Name: tc.Function.Name, ArgumentsJSON: rawArgsString(tc.Function.Arguments), Origin: "provider_tool_call", ApprovalRequired: true, Executed: false})
		}
		return response.Message.Content, calls, response.Model, nil
	default:
		return "", nil, "", errors.New("unsupported provider response")
	}
}
