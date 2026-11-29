package middleware

import (
	"fmt"
	"strings"
	"sync"
	"time"
)

// 令牌吊销表：记录已被主动作废的 jti，直到该令牌自然过期。
//
// 为什么需要它：JWT 是无状态的，签发后服务端无法“收回”。注销、改密、检测到
// 令牌泄露时，如果没有吊销表，旧令牌在 24 小时内依然可用——这正是重放攻击
// 能成立的原因。表内条目到期后自动清理，不会无限增长。
type revocationStore struct {
	mu      sync.RWMutex
	entries map[string]time.Time
}

var revocations = &revocationStore{entries: make(map[string]time.Time)}

// TokenExpirySeconds 返回令牌有效期（秒），供注销响应告知客户端。
func TokenExpirySeconds() int64 {
	return int64(jwtExpiry.Seconds())
}

// RevokeJTI 作废一个令牌标识，expiresAt 之后条目自动失效。
func RevokeJTI(jti string, expiresAt time.Time) {
	jti = strings.TrimSpace(jti)
	if jti == "" {
		return
	}
	if expiresAt.IsZero() {
		expiresAt = time.Now().Add(jwtExpiry)
	}
	revocations.mu.Lock()
	defer revocations.mu.Unlock()
	revocations.purgeLocked(time.Now())
	revocations.entries[jti] = expiresAt
}

// IsRevoked 判断令牌是否已被作废。过期条目在读取时顺手清理。
func IsRevoked(jti string) bool {
	jti = strings.TrimSpace(jti)
	if jti == "" {
		return false
	}
	now := time.Now()

	revocations.mu.RLock()
	expiry, ok := revocations.entries[jti]
	revocations.mu.RUnlock()
	if !ok {
		return false
	}
	if now.After(expiry) {
		revocations.mu.Lock()
		delete(revocations.entries, jti)
		revocations.mu.Unlock()
		return false
	}
	return true
}

// RevokeToken 校验签名后作废整枚令牌，返回被作废的 jti。
func RevokeToken(tokenString string) (string, error) {
	claims, err := ParseTokenVerified(strings.TrimSpace(tokenString))
	if err != nil {
		return "", err
	}
	if claims.ID == "" {
		return "", fmt.Errorf("token has no jti")
	}
	expiry := time.Now().Add(jwtExpiry)
	if claims.ExpiresAt != nil {
		expiry = claims.ExpiresAt.Time
	}
	RevokeJTI(claims.ID, expiry)
	return claims.ID, nil
}

// ResetRevocations 仅用于测试：清空吊销表，避免用例之间互相污染。
func ResetRevocations() {
	revocations.mu.Lock()
	defer revocations.mu.Unlock()
	revocations.entries = make(map[string]time.Time)
}

// RevocationCount 返回当前吊销条目数，供测试与运维观测。
func RevocationCount() int {
	revocations.mu.RLock()
	defer revocations.mu.RUnlock()
	return len(revocations.entries)
}

func (s *revocationStore) purgeLocked(now time.Time) {
	for jti, expiry := range s.entries {
		if now.After(expiry) {
			delete(s.entries, jti)
		}
	}
}
