package middleware

import (
	"net/url"
	"os"
	"regexp"
	"strings"
)

// DefaultDevelopmentOrigins is the shared development allowlist used by both
// the HTTP CORS middleware and the WebSocket origin check. Production
// deployments are expected to override it through ALLOWED_ORIGINS.
func DefaultDevelopmentOrigins() []string {
	return []string{
		"http://localhost:8088",
		"http://127.0.0.1:8088",
		"http://localhost:8889",
		"http://127.0.0.1:8889",
		"http://localhost:8000",
		"http://127.0.0.1:8000",
		"http://localhost:3000",
		"http://127.0.0.1:3000",
		"http://localhost:5173",
		"http://127.0.0.1:5173",
		"http://localhost:5500",
		"http://127.0.0.1:5500",
		"http://localhost:8090",
		"http://127.0.0.1:8090",
		"http://localhost:8099",
		"http://127.0.0.1:8099",
	}
}

// AllowedOriginsFromEnv resolves the browser origin allowlist. The boolean
// reports whether the value came from the environment.
func AllowedOriginsFromEnv() ([]string, bool) {
	raw := strings.TrimSpace(os.Getenv("ALLOWED_ORIGINS"))
	if raw == "" {
		return DefaultDevelopmentOrigins(), false
	}
	origins := make([]string, 0, len(strings.Split(raw, ",")))
	for _, item := range strings.Split(raw, ",") {
		if trimmed := strings.TrimSpace(item); trimmed != "" {
			origins = append(origins, trimmed)
		}
	}
	return origins, true
}

// allowedOriginSet builds a normalized lookup table for origin comparisons.
func allowedOriginSet() map[string]struct{} {
	origins, _ := AllowedOriginsFromEnv()
	set := make(map[string]struct{}, len(origins))
	for _, origin := range origins {
		if normalized := normalizeOrigin(origin); normalized != "" {
			set[normalized] = struct{}{}
		}
	}
	return set
}

func normalizeOrigin(origin string) string {
	trimmed := strings.ToLower(strings.TrimSpace(origin))
	return strings.TrimSuffix(trimmed, "/")
}

// OriginAllowed reports whether a WebSocket upgrade request may proceed.
//
// An empty Origin is accepted because non-browser clients (for example the
// Node.js ws client used by the Cursor extension) do not send one and cannot
// be used for cross-site request forgery. Browser origins must either match the
// request host (same-origin deployment) or appear in the configured allowlist.
func OriginAllowed(origin, requestHost string) bool {
	origin = strings.TrimSpace(origin)
	if origin == "" {
		return true
	}
	parsed, err := url.Parse(origin)
	if err != nil || parsed.Host == "" {
		return false
	}
	if requestHost != "" && strings.EqualFold(parsed.Host, requestHost) {
		return true
	}
	_, ok := allowedOriginSet()[normalizeOrigin(parsed.Scheme+"://"+parsed.Host)]
	return ok
}

var sensitiveQueryPattern = regexp.MustCompile(`(?i)((?:^|[?&])(?:token|access_token|id_token|authorization|password|access_code)=)[^&#\s]*`)

// RedactSensitiveQuery removes credentials from a URL or query string so access
// logs and error messages never persist bearer material.
func RedactSensitiveQuery(value string) string {
	if value == "" || !strings.Contains(value, "=") {
		return value
	}
	return sensitiveQueryPattern.ReplaceAllString(value, "${1}[REDACTED]")
}
