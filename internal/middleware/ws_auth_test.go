package middleware

import (
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/golang-jwt/jwt/v5"
)

const wsAuthTestSecret = "ws-auth-test-secret"

func runWSAuth(t *testing.T, request *http.Request) *httptest.ResponseRecorder {
	t.Helper()
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.Use(WSAuth())
	router.GET("/ws", func(c *gin.Context) {
		userID, _ := GetUserID(c)
		role, _ := GetRole(c)
		c.JSON(http.StatusOK, gin.H{"user_id": userID, "role": role})
	})
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)
	return recorder
}

func TestWSAuthAcceptsTokenFromHeader(t *testing.T) {
	t.Setenv("JWT_SECRET", wsAuthTestSecret)
	token, err := GenerateTokenWithRole("user_header", "workspace", "caregiver")
	if err != nil {
		t.Fatalf("generate token: %v", err)
	}

	request := httptest.NewRequest(http.MethodGet, "/ws?userId=user_header", nil)
	request.Header.Set("Authorization", "Bearer "+token)
	response := runWSAuth(t, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
	}
	if !strings.Contains(response.Body.String(), "user_header") {
		t.Fatalf("identity not propagated: %s", response.Body.String())
	}
}

func TestWSAuthAcceptsTokenFromSubprotocol(t *testing.T) {
	t.Setenv("JWT_SECRET", wsAuthTestSecret)
	token, err := GenerateTokenWithRole("user_subprotocol", "workspace", "caregiver")
	if err != nil {
		t.Fatalf("generate token: %v", err)
	}

	request := httptest.NewRequest(http.MethodGet, "/ws", nil)
	request.Header.Set("Sec-WebSocket-Protocol", WSSubprotocol+", "+token)
	response := runWSAuth(t, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
	}
}

func TestWSAuthAcceptsTokenFromQuery(t *testing.T) {
	t.Setenv("JWT_SECRET", wsAuthTestSecret)
	token, err := GenerateTokenWithRole("user_query", "workspace", "caregiver")
	if err != nil {
		t.Fatalf("generate token: %v", err)
	}

	request := httptest.NewRequest(http.MethodGet, "/ws?token="+url.QueryEscape(token), nil)
	response := runWSAuth(t, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
	}
}

func TestWSAuthRejectsMissingInvalidAndExpiredTokens(t *testing.T) {
	t.Setenv("JWT_SECRET", wsAuthTestSecret)
	expiredToken := signedTokenWithExpiry(t, wsAuthTestSecret, "user_expired", time.Now().Add(-2*time.Hour))

	cases := []struct {
		name    string
		request func() *http.Request
	}{
		{
			name: "missing",
			request: func() *http.Request {
				return httptest.NewRequest(http.MethodGet, "/ws?userId=user_1", nil)
			},
		},
		{
			name: "invalid signature",
			request: func() *http.Request {
				return httptest.NewRequest(http.MethodGet, "/ws?token=not.a.token", nil)
			},
		},
		{
			name: "expired",
			request: func() *http.Request {
				return httptest.NewRequest(http.MethodGet, "/ws?token="+url.QueryEscape(expiredToken), nil)
			},
		},
		{
			name: "non bearer authorization",
			request: func() *http.Request {
				request := httptest.NewRequest(http.MethodGet, "/ws", nil)
				request.Header.Set("Authorization", "Basic dXNlcjpwYXNz")
				return request
			},
		},
	}

	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			response := runWSAuth(t, testCase.request())
			if response.Code != http.StatusUnauthorized {
				t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
			}
		})
	}
}

func TestWSAuthRejectsDemoTokenEvenWhenSigned(t *testing.T) {
	t.Setenv("JWT_SECRET", wsAuthTestSecret)
	token, err := GenerateTokenWithRole("demo-user", "workspace", "demo")
	if err != nil {
		t.Fatalf("generate demo token: %v", err)
	}

	response := runWSAuth(t, httptest.NewRequest(http.MethodGet, "/ws?token="+url.QueryEscape(token), nil))
	if response.Code != http.StatusUnauthorized {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
	}
}

func TestParseTokenVerifiedRejectsUnsignedDemoToken(t *testing.T) {
	t.Setenv("JWT_SECRET", wsAuthTestSecret)
	payload, err := json.Marshal(map[string]interface{}{"user_id": "demo-user", "role": "demo"})
	if err != nil {
		t.Fatalf("marshal payload: %v", err)
	}
	token := "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9." + encodeSegment(payload) + ".unsigned"

	if _, err := ParseTokenVerified(token); err == nil {
		t.Fatal("expected unsigned demo token to be rejected")
	}
}

func TestParseTokenVerifiedDoesNotLeakTokenInError(t *testing.T) {
	t.Setenv("JWT_SECRET", wsAuthTestSecret)
	secretToken := "secret-looking-token-value"
	_, err := ParseTokenVerified(secretToken)
	if err == nil {
		t.Fatal("expected error")
	}
	if strings.Contains(err.Error(), secretToken) {
		t.Fatalf("error leaks token material: %v", err)
	}
}

func TestRedactSensitiveQuery(t *testing.T) {
	cases := map[string]string{
		"/ws?userId=user_1&token=abc.def.ghi":            "/ws?userId=user_1&token=[REDACTED]",
		"/ws?token=abc&workspace=/repo":                  "/ws?token=[REDACTED]&workspace=/repo",
		"/api/auth/login?access_code=1234":               "/api/auth/login?access_code=[REDACTED]",
		"/health":                                        "/health",
		"http://host/ws?Access_Token=abc123":             "http://host/ws?Access_Token=[REDACTED]",
		"/ws?userId=user_1&workspace=/home/user/project": "/ws?userId=user_1&workspace=/home/user/project",
	}
	for input, want := range cases {
		if got := RedactSensitiveQuery(input); got != want {
			t.Fatalf("RedactSensitiveQuery(%q) = %q, want %q", input, got, want)
		}
	}
}

func TestOriginAllowed(t *testing.T) {
	cases := []struct {
		name     string
		origin   string
		host     string
		expected bool
	}{
		{name: "empty origin", origin: "", host: "localhost:8088", expected: true},
		{name: "same origin", origin: "http://localhost:8088", host: "localhost:8088", expected: true},
		{name: "whitelisted dev port", origin: "http://localhost:3000", host: "localhost:8088", expected: true},
		{name: "unknown origin", origin: "https://evil.example.com", host: "localhost:8088", expected: false},
		{name: "malformed origin", origin: "not a url", host: "localhost:8088", expected: false},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			if got := OriginAllowed(testCase.origin, testCase.host); got != testCase.expected {
				t.Fatalf("OriginAllowed(%q, %q) = %v, want %v", testCase.origin, testCase.host, got, testCase.expected)
			}
		})
	}
}

func signedTokenWithExpiry(t *testing.T, secret, userID string, expiresAt time.Time) string {
	t.Helper()
	token := jwt.NewWithClaims(jwt.SigningMethodHS256, &Claims{
		UserID: userID,
		Role:   "caregiver",
		RegisteredClaims: jwt.RegisteredClaims{
			ExpiresAt: jwt.NewNumericDate(expiresAt),
			IssuedAt:  jwt.NewNumericDate(expiresAt.Add(-time.Hour)),
			Issuer:    "context-keeper",
		},
	})
	signed, err := token.SignedString([]byte(secret))
	if err != nil {
		t.Fatalf("sign token: %v", err)
	}
	return signed
}

func encodeSegment(raw []byte) string {
	return base64.RawURLEncoding.EncodeToString(raw)
}
