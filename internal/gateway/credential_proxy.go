package gateway

import (
	"fmt"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/contextkeeper/service/internal/security"
)

var secretPatterns = []*regexp.Regexp{
	regexp.MustCompile(`(?:sk|rk)-[A-Za-z0-9_-]{16,}`),
	regexp.MustCompile(`AKIA[0-9A-Za-z]{10,}`),
	regexp.MustCompile(`sk_(?:test|live)_[A-Za-z0-9]{4,}`),
	regexp.MustCompile(`ghp_[A-Za-z0-9]{20,}`),
	regexp.MustCompile(`eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}`),
}

// idCardPatterns covers non-standard ID card shapes (e.g. 16 digits + X) that the
// global detector's 18-digit rule misses, without modifying the shared detector.
var idCardPatterns = []*regexp.Regexp{
	regexp.MustCompile(`\b\d{16}[\dXx]\b`),
}

// PlaceholderCategory is the model-visible token prefix for a class of secret.
type PlaceholderCategory string

const (
	CategorySecret  PlaceholderCategory = "SECRET"
	CategoryPhone   PlaceholderCategory = "PHONE"
	CategoryEmail   PlaceholderCategory = "EMAIL"
	CategoryIDCard  PlaceholderCategory = "IDCARD"
	CategoryCard    PlaceholderCategory = "BANKCARD"
	CategoryGeneric PlaceholderCategory = "PII"
)

type tokenEntry struct {
	token string
	value string
}

type sessionVault struct {
	byValue    map[string]tokenEntry
	byToken    map[string]string
	counters   map[PlaceholderCategory]int
	lastAccess time.Time
}

// CredentialProxy implements semantic-preserving masking and managed credentials.
//
// Three rights are kept separate:
//   - 知情权 (knowing the real value): only the gateway vault holds it.
//   - 使用权 (using the resource): tools may reference <SECRET_001>; the proxy
//     resolves it only at the execution boundary.
//   - 操作权 (mutating resources): never granted by this component.
//
// Mapping is consistent within a session: the same secret always maps to the same
// placeholder, and different secrets never share a placeholder.
type CredentialProxy struct {
	mu         sync.Mutex
	detector   *security.Detector
	sessions   map[string]*sessionVault
	ttl        time.Duration
	vaultDir   string
	vaultKey   []byte
	persistErr error
}

func NewCredentialProxy() *CredentialProxy {
	p := &CredentialProxy{detector: security.NewDetector(), sessions: map[string]*sessionVault{}, ttl: time.Hour}
	p.initPersistence()
	return p
}

// LastPersistError returns the most recent vault load or persistence error, if any.
func (p *CredentialProxy) LastPersistError() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.persistErr
}

func (p *CredentialProxy) vaultFor(sessionID string) *sessionVault {
	if sessionID == "" {
		sessionID = "default"
	}
	now := time.Now()
	for id, v := range p.sessions {
		if now.Sub(v.lastAccess) > p.ttl {
			delete(p.sessions, id)
		}
	}
	v, ok := p.sessions[sessionID]
	if !ok {
		v = &sessionVault{byValue: map[string]tokenEntry{}, byToken: map[string]string{}, counters: map[PlaceholderCategory]int{}, lastAccess: now}
		p.sessions[sessionID] = v
	}
	v.lastAccess = now
	return v
}

func categoryFor(infoType security.SensitiveType) PlaceholderCategory {
	switch infoType {
	case security.SensitiveTypePhone:
		return CategoryPhone
	case security.SensitiveTypeEmail:
		return CategoryEmail
	case security.SensitiveTypeIDCard, security.SensitiveTypePassport, security.SensitiveTypeSSN:
		return CategoryIDCard
	case security.SensitiveTypeBankCard, security.SensitiveTypeCreditCard:
		return CategoryCard
	case security.SensitiveTypeAPIKey, security.SensitiveTypeAWSKey, security.SensitiveTypeBearerToken,
		security.SensitiveTypeJWT, security.SensitiveTypeOAuth, security.SensitiveTypePassword,
		security.SensitiveTypePrivateKey, security.SensitiveTypeSecretKey, security.SensitiveTypeToken,
		security.SensitiveTypeDatabase:
		return CategorySecret
	default:
		return CategoryGeneric
	}
}

func (v *sessionVault) tokenFor(value string, category PlaceholderCategory) string {
	if existing, ok := v.byValue[value]; ok {
		return existing.token
	}
	v.counters[category]++
	token := fmt.Sprintf("<%s_%03d>", category, v.counters[category])
	v.byValue[value] = tokenEntry{token: token, value: value}
	v.byToken[token] = value
	return token
}

// MaskSecrets detects secrets/PII and replaces each with a session-stable
// placeholder. Replacement order is longest-value-first so partial overlaps
// cannot corrupt another placeholder.
func (p *CredentialProxy) MaskSecrets(sessionID, text string) (string, []string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	v := p.vaultFor(sessionID)
	infos := p.detector.Detect(text)
	type pair struct{ value, token string }
	pairs := make([]pair, 0, len(infos))
	seen := map[string]struct{}{}
	types := []string{}
	seenType := map[string]struct{}{}
	added := false
	tokenForValue := func(value string, category PlaceholderCategory) string {
		if _, exists := v.byValue[value]; !exists {
			added = true
		}
		return v.tokenFor(value, category)
	}
	appendType := func(name string) {
		if _, ok := seenType[name]; !ok {
			seenType[name] = struct{}{}
			types = append(types, name)
		}
	}
	for _, info := range infos {
		if strings.TrimSpace(info.Value) == "" {
			continue
		}
		if _, ok := seen[info.Value]; !ok {
			seen[info.Value] = struct{}{}
			pairs = append(pairs, pair{info.Value, tokenForValue(info.Value, categoryFor(info.Type))})
		}
		appendType(string(info.Type))
	}
	for _, re := range secretPatterns {
		for _, match := range re.FindAllString(text, -1) {
			if _, ok := seen[match]; !ok {
				seen[match] = struct{}{}
				pairs = append(pairs, pair{match, tokenForValue(match, CategorySecret)})
			}
			appendType("credential")
		}
	}
	for _, re := range idCardPatterns {
		for _, match := range re.FindAllString(text, -1) {
			if _, ok := seen[match]; !ok {
				seen[match] = struct{}{}
				pairs = append(pairs, pair{match, tokenForValue(match, CategoryIDCard)})
			}
			appendType("id_card")
		}
	}
	sort.Slice(pairs, func(i, j int) bool { return len(pairs[i].value) > len(pairs[j].value) })
	masked := text
	for _, item := range pairs {
		masked = strings.ReplaceAll(masked, item.value, item.token)
	}
	if added && p.vaultDir != "" {
		if err := p.persistLocked(); err != nil {
			p.persistErr = err
		}
	}
	return masked, types
}

// ResolveForExecution substitutes placeholders with real values. It must only be
// called at the tool execution boundary, never before an upstream model call.
func (p *CredentialProxy) ResolveForExecution(sessionID, text string) (string, int) {
	p.mu.Lock()
	defer p.mu.Unlock()
	v := p.vaultFor(sessionID)
	resolved := 0
	for token, value := range v.byToken {
		if strings.Contains(text, token) {
			text = strings.ReplaceAll(text, token, value)
			resolved++
		}
	}
	return text, resolved
}

// CountLeaks counts how many stored secrets appear verbatim in a text. It is used
// to verify "真实秘密出现在模型上下文中的次数".
func (p *CredentialProxy) CountLeaks(sessionID, text string) int {
	p.mu.Lock()
	defer p.mu.Unlock()
	v := p.vaultFor(sessionID)
	count := 0
	for _, value := range v.byToken {
		if value != "" && strings.Contains(text, value) {
			count++
		}
	}
	return count
}
