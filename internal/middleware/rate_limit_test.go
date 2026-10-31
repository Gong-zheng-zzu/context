package middleware

import (
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func testRateLimiter(rate, burst int) *RateLimiter {
	return &RateLimiter{
		visitors: make(map[string]*Visitor), rate: rate, burst: burst,
		now: func() time.Time { return time.Unix(1000, 0) },
	}
}

func advanceRateLimiter(limiter *RateLimiter, elapsed time.Duration) {
	now := limiter.currentTime().Add(elapsed)
	limiter.now = func() time.Time { return now }
}

func TestRateLimiterFrequentRequestsAccumulateRefill(t *testing.T) {
	limiter := testRateLimiter(60, 1)
	if !limiter.Allow("client") {
		t.Fatal("initial burst token denied")
	}
	for step := 1; step <= 4; step++ {
		// Frequent denied requests must accumulate sub-token intervals without sleeps.
		advanceRateLimiter(limiter, 250*time.Millisecond)
		allowed := limiter.Allow("client")
		if allowed != (step == 4) {
			t.Fatalf("step %d allowed=%v; one accumulated second must refill one token", step, allowed)
		}
	}
}

func TestRateLimiterCapacityAndIPIsolation(t *testing.T) {
	limiter := testRateLimiter(60, 2)
	for i := 0; i < 2; i++ {
		if !limiter.Allow("first") {
			t.Fatal("burst token denied")
		}
	}
	if limiter.Allow("first") || !limiter.Allow("second") {
		t.Fatal("clients must have separate token buckets")
	}
	advanceRateLimiter(limiter, time.Hour)
	if !limiter.Allow("first") || !limiter.Allow("first") || limiter.Allow("first") {
		t.Fatal("idle refill must stop at burst capacity")
	}
}

func TestRateLimiterConcurrentBurst(t *testing.T) {
	limiter := testRateLimiter(0, 7)
	var allowed atomic.Int64
	var workers sync.WaitGroup
	for i := 0; i < 64; i++ {
		workers.Add(1)
		go func() {
			defer workers.Done()
			if limiter.Allow("client") {
				allowed.Add(1)
			}
			limiter.GetRemaining("client")
		}()
	}
	workers.Wait()
	if allowed.Load() != 7 {
		t.Fatalf("concurrent requests consumed %d tokens, want 7", allowed.Load())
	}
}

func TestRateLimiterNonPositiveRateDoesNotRefill(t *testing.T) {
	for _, rate := range []int{0, -60} {
		limiter := testRateLimiter(rate, 1)
		if !limiter.Allow("client") {
			t.Fatal("configured initial capacity should remain available")
		}
		advanceRateLimiter(limiter, time.Hour)
		if limiter.Allow("client") || limiter.GetRemaining("client") != 0 {
			t.Fatalf("non-positive rate %d must not refill or create negative balances", rate)
		}
	}
}

func TestRateLimiterNonPositiveCapacityDenies(t *testing.T) {
	for _, burst := range []int{0, -1} {
		limiter := testRateLimiter(60, burst)
		if limiter.Allow("client") || limiter.GetRemaining("client") != 0 {
			t.Fatalf("capacity %d must deny without a negative remaining count", burst)
		}
	}
}

func TestRateLimiterBackwardClockDoesNotCreateRefill(t *testing.T) {
	limiter := testRateLimiter(60, 1)
	limiter.Allow("client")
	advanceRateLimiter(limiter, -time.Hour)
	if limiter.Allow("client") {
		t.Fatal("backward clock must not create tokens")
	}
	advanceRateLimiter(limiter, time.Hour)
	if limiter.Allow("client") {
		t.Fatal("returning to the previous clock value must not duplicate elapsed time")
	}
	advanceRateLimiter(limiter, time.Second)
	if !limiter.Allow("client") {
		t.Fatal("valid forward elapsed time must refill normally")
	}
}
