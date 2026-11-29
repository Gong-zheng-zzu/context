package api

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"image"
	"image/color"
	"image/png"
	"math"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"net/textproto"
	"os"
	"path/filepath"
	"testing"

	"github.com/contextkeeper/service/internal/multimodal/audio"

	"github.com/contextkeeper/service/internal/config"
	"github.com/contextkeeper/service/internal/middleware"
	"github.com/contextkeeper/service/internal/services"
	"github.com/contextkeeper/service/internal/store"
	"github.com/gin-gonic/gin"
)

func multimodalRouter(authenticated bool) *gin.Engine {
	router := gin.New()
	if authenticated {
		router.Use(func(c *gin.Context) {
			c.Set(CtxKeyUserID, "caregiver_001")
			c.Set("traceId", "multimodal-trace-001")
			c.Next()
		})
	}
	handler := &Handler{}
	router.POST("/image", handler.HandleImageDeIdentification)
	router.POST("/audio", handler.HandlePCMPrivacyAnalysis)
	return router
}

type testASRProvider struct {
	transcript string
	gotPCM     []byte
	gotRate    int
	err        error
}

func (p *testASRProvider) Transcribe(_ context.Context, pcm []byte, sampleRate int) (string, error) {
	p.gotPCM = append([]byte(nil), pcm...)
	p.gotRate = sampleRate
	return p.transcript, p.err
}

func TestImageDeIdentificationRequiresAuthenticatedIdentity(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := multimodalRouter(false)
	request := newImageRequest(t, "image/png", testPNG(t))
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusUnauthorized {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
}

func TestCompetitionMultimodalRouteRegistrationUsesVersionedPaths(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	(&Handler{}).RegisterCompetitionMultimodalRoutes(router.Group("/api"))
	paths := make(map[string]bool)
	for _, route := range router.Routes() {
		paths[route.Method+" "+route.Path] = true
	}
	if !paths["POST /api/v1/multimodal/image/deidentify"] || !paths["POST /api/v1/multimodal/image/deidentify-ingest"] || !paths["POST /api/v1/multimodal/image/fixture-evaluation"] || !paths["POST /api/v1/multimodal/audio/privacy-analysis"] || !paths["POST /api/v1/multimodal/audio/transcribe-ingest"] {
		t.Fatalf("competition multimodal routes = %#v", paths)
	}
}

func TestImageFixtureEvaluationReturnsMeasuredMetricsAndDatasetHash(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	router.Use(func(c *gin.Context) {
		c.Set(CtxKeyUserID, "demo_user")
		c.Set("traceId", "image-fixture-trace")
		c.Next()
	})
	(&Handler{}).RegisterCompetitionMultimodalRoutes(router.Group("/api"))
	request := httptest.NewRequest(http.MethodPost, "/api/v1/multimodal/image/fixture-evaluation", nil)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	var payload struct {
		Status   string `json:"status"`
		Evidence string `json:"evidence_level"`
		TraceID  string `json:"trace_id"`
		Dataset  struct {
			Name    string `json:"name"`
			SHA256  string `json:"sha256"`
			Samples int    `json:"samples"`
		} `json:"dataset"`
		Metrics struct {
			Accuracy  float64 `json:"accuracy"`
			Precision float64 `json:"precision"`
			Recall    float64 `json:"recall"`
			F1        float64 `json:"f1"`
			TP        int     `json:"tp"`
			FP        int     `json:"fp"`
			TN        int     `json:"tn"`
			FN        int     `json:"fn"`
		} `json:"metrics"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &payload); err != nil {
		t.Fatal(err)
	}
	if payload.Status != "synthetic_demo_only" || payload.Evidence != "controlled_synthetic_fixture" || payload.TraceID != "image-fixture-trace" {
		t.Fatalf("missing synthetic-evaluation evidence: %+v", payload)
	}
	if payload.Dataset.Name != "synthetic_qr_fixture_v1" || len(payload.Dataset.SHA256) != 64 || payload.Dataset.Samples != 8 {
		t.Fatalf("invalid dataset evidence: %+v", payload.Dataset)
	}
	if payload.Metrics.TP+payload.Metrics.FP+payload.Metrics.TN+payload.Metrics.FN != payload.Dataset.Samples {
		t.Fatalf("confusion matrix does not account for the complete fixture set: %+v", payload.Metrics)
	}
	t.Logf("measured synthetic fixture metrics: accuracy=%.3f precision=%.3f recall=%.3f f1=%.3f confusion=(tp:%d fp:%d tn:%d fn:%d) sha256=%s", payload.Metrics.Accuracy, payload.Metrics.Precision, payload.Metrics.Recall, payload.Metrics.F1, payload.Metrics.TP, payload.Metrics.FP, payload.Metrics.TN, payload.Metrics.FN, payload.Dataset.SHA256)
	for name, value := range map[string]float64{"accuracy": payload.Metrics.Accuracy, "precision": payload.Metrics.Precision, "recall": payload.Metrics.Recall, "f1": payload.Metrics.F1} {
		if value < 0 || value > 1 {
			t.Fatalf("%s outside [0,1]: %v", name, value)
		}
	}
}

func TestImagePersistStoresOnlyDerivativeAndSessionDeletionRemovesIt(t *testing.T) {
	gin.SetMode(gin.TestMode)
	root := t.TempDir()
	sessionStore, err := store.NewSessionStore(root)
	if err != nil {
		t.Fatal(err)
	}
	if err := sessionStore.EnsureSessionOwner("agent-session", "caregiver_001"); err != nil {
		t.Fatal(err)
	}
	base := services.NewContextService(nil, sessionStore, &config.Config{})
	contextService := services.NewLLMDrivenContextServiceWithEngines(base, nil)
	chain, err := services.NewAuditChain(filepath.Join(root, "audit", "events.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	handler := &Handler{contextService: contextService, auditChain: chain}
	router := gin.New()
	router.Use(func(c *gin.Context) {
		c.Set(CtxKeyUserID, "caregiver_001")
		c.Set("user_id", "caregiver_001")
		c.Next()
	})
	handler.RegisterCompetitionMultimodalRoutes(router.Group("/api"))
	original := testPNG(t)
	request := newImagePersistRequest(t, original, "agent-session")
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	var payload map[string]interface{}
	if err := json.Unmarshal(response.Body.Bytes(), &payload); err != nil {
		t.Fatal(err)
	}
	if payload["derivative_persisted"] != true || payload["original_returned"] != false {
		t.Fatalf("unexpected persistence evidence: %#v", payload)
	}
	entries, err := os.ReadDir(filepath.Join(root, "session-artifacts", "agent-session"))
	if err != nil || len(entries) != 1 {
		t.Fatalf("derivative artifact entries=%d err=%v", len(entries), err)
	}
	stored, err := os.ReadFile(filepath.Join(root, "session-artifacts", "agent-session", entries[0].Name()))
	if err != nil {
		t.Fatal(err)
	}
	derivative, err := base64.StdEncoding.DecodeString(payload["deidentified_image"].(string)[len("data:image/png;base64,"):])
	if err != nil {
		t.Fatal(err)
	}
	// 落盘内容必须与响应返回的派生图完全一致；只有在确实执行了区域处理时才要求
	// 它与原图不同（无敏感区域时派生图本就等于原图，重编码是确定性的）。
	if !bytes.Equal(stored, derivative) {
		t.Fatal("session artifact must contain exactly the returned derivative")
	}
	appliedRegions, _ := payload["applied_regions"].(float64)
	if appliedRegions > 0 && bytes.Equal(stored, original) {
		t.Fatal("de-identified derivative must not equal the original image once regions were applied")
	}
	if _, err := sessionStore.DeleteSession("agent-session"); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(root, "session-artifacts", "agent-session")); !os.IsNotExist(err) {
		t.Fatalf("session derivative survived deletion: %v", err)
	}
}

func newImagePersistRequest(t *testing.T, imageData []byte, sessionID string) *http.Request {
	t.Helper()
	var body bytes.Buffer
	writer := multipart.NewWriter(&body)
	if err := writer.WriteField("session_id", sessionID); err != nil {
		t.Fatal(err)
	}
	if err := writer.WriteField("persist", "true"); err != nil {
		t.Fatal(err)
	}
	part, err := writer.CreateFormFile("image", "synthetic.png")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := part.Write(imageData); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	request := httptest.NewRequest(http.MethodPost, "/api/v1/multimodal/image/deidentify-ingest", &body)
	request.Header.Set("Content-Type", writer.FormDataContentType())
	return request
}

func TestAudioTranscribeAndIngestReportsASRUnavailable(t *testing.T) {
	gin.SetMode(gin.TestMode)
	// 该方法测的是 /v1/multimodal/audio/transcribe-ingest 的降级路径，
	// 必须用真实路由注册；multimodalRouter 只挂了 /image 和 /audio 两个短路径。
	handler := &Handler{}
	router := gin.New()
	router.Use(func(c *gin.Context) {
		c.Set(CtxKeyUserID, "caregiver_001")
		c.Set("user_id", "caregiver_001")
		c.Next()
	})
	handler.RegisterCompetitionMultimodalRoutes(router.Group("/api"))
	request := newAudioIngestRequest(t, testPCM16LE(16000, 100))
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusServiceUnavailable {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	var payload map[string]interface{}
	if err := json.Unmarshal(response.Body.Bytes(), &payload); err != nil {
		t.Fatal(err)
	}
	if payload["status"] != "asr_unavailable" || payload["raw_pcm_persisted"] != false {
		t.Fatalf("unexpected ASR unavailable status: %#v", payload)
	}
}

func TestAudioTranscribeAndIngestPassesOnlyTranscriptToMemoryPipeline(t *testing.T) {
	gin.SetMode(gin.TestMode)
	provider := &testASRProvider{transcript: "agent completed deployment after approval"}
	handler := &Handler{asrProvider: provider}
	router := gin.New()
	router.Use(func(c *gin.Context) {
		c.Set(CtxKeyUserID, "agent-user-1")
		c.Set("user_id", "agent-user-1")
		c.Set("tenant_id", "tenant-1")
		c.Set("workspace_id", "workspace-1")
		c.Set("traceId", "audio-ingest-trace-1")
		c.Next()
	})
	handler.RegisterCompetitionMultimodalRoutes(router.Group("/api"))
	raw := testPCM16LE(16000, 100)
	request := newAudioIngestRequest(t, raw)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	if provider.gotRate != 16000 || !bytes.Equal(provider.gotPCM, raw) {
		t.Fatalf("provider did not receive bounded in-memory PCM")
	}
	var payload map[string]interface{}
	if err := json.Unmarshal(response.Body.Bytes(), &payload); err != nil {
		t.Fatal(err)
	}
	audioEvidence, ok := payload["audio"].(map[string]interface{})
	if !ok || audioEvidence["status"] != "transcribed_local" || audioEvidence["raw_pcm_persisted"] != false {
		t.Fatalf("missing safe audio evidence: %#v", payload["audio"])
	}
	envelope, ok := payload["envelope"].(map[string]interface{})
	if !ok || envelope["source_type"] != "audio_asr_transcript" {
		t.Fatalf("transcript did not use generic memory envelope: %#v", payload["envelope"])
	}
	if bytes.Contains(response.Body.Bytes(), []byte(base64.StdEncoding.EncodeToString(raw))) {
		t.Fatal("response leaked raw PCM")
	}
}

func TestEnvASRProviderUnconfiguredIsExplicit(t *testing.T) {
	t.Setenv("WHISPER_ASR_COMMAND", "")
	provider := audio.NewEnvASRProvider()
	_, err := provider.Transcribe(context.Background(), testPCM16LE(16000, 100), 16000)
	if !errors.Is(err, audio.ErrASRUnavailable) {
		t.Fatalf("Transcribe error=%v, want ErrASRUnavailable", err)
	}
}

func newAudioIngestRequest(t *testing.T, pcm []byte) *http.Request {
	t.Helper()
	body, err := json.Marshal(map[string]interface{}{
		"encoding": "pcm_s16le", "sample_rate": 16000,
		"pcm_base64": base64.StdEncoding.EncodeToString(pcm),
		"session_id": "session-a", "persist": false,
	})
	if err != nil {
		t.Fatal(err)
	}
	request := httptest.NewRequest(http.MethodPost, "/api/v1/multimodal/audio/transcribe-ingest", bytes.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	return request
}

func TestCompetitionMultimodalRoutesRequireJWTAtProductionBoundary(t *testing.T) {
	gin.SetMode(gin.TestMode)
	t.Setenv("JWT_SECRET", "multimodal-route-test-secret")
	router := gin.New()
	protected := router.Group("/api")
	protected.Use(middleware.JWTAuth())
	(&Handler{}).RegisterCompetitionMultimodalRoutes(protected)

	unauthenticated := httptest.NewRequest(http.MethodPost, "/api/v1/multimodal/audio/privacy-analysis", nil)
	denied := httptest.NewRecorder()
	router.ServeHTTP(denied, unauthenticated)
	if denied.Code != http.StatusUnauthorized {
		t.Fatalf("unauthenticated status=%d body=%s", denied.Code, denied.Body.String())
	}

	token, err := middleware.GenerateToken("caregiver_001", "competition")
	if err != nil {
		t.Fatalf("GenerateToken: %v", err)
	}
	authenticated := httptest.NewRequest(http.MethodPost, "/api/v1/multimodal/audio/privacy-analysis", nil)
	authenticated.Header.Set("Authorization", "Bearer "+token)
	allowed := httptest.NewRecorder()
	router.ServeHTTP(allowed, authenticated)
	if allowed.Code != http.StatusBadRequest {
		t.Fatalf("authenticated status=%d body=%s", allowed.Code, allowed.Body.String())
	}
}

func TestImageDeIdentificationProcessesOnlyInMemoryDerivative(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := multimodalRouter(true)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, newImageRequest(t, "image/png", testPNG(t)))
	if response.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	var payload map[string]interface{}
	if err := json.Unmarshal(response.Body.Bytes(), &payload); err != nil {
		t.Fatalf("decode response: %v", err)
	}
	if payload["execution_mode"] != "memory_only" || payload["original_returned"] != false || payload["persisted"] != false {
		t.Fatalf("unsafe execution evidence: %#v", payload)
	}
	imageData, ok := payload["deidentified_image"].(string)
	if !ok || len(imageData) < 64 || imageData[:22] != "data:image/png;base64," {
		t.Fatalf("missing derivative image: %#v", payload["deidentified_image"])
	}
	if _, leaksOriginal := payload["original"]; leaksOriginal {
		t.Fatalf("response must not contain the original image: %s", response.Body.String())
	}
	if payload["trace_id"] != "multimodal-trace-001" {
		t.Fatalf("missing trace evidence: %#v", payload)
	}
	if _, exists := payload["detection_confidence"]; !exists || payload["confidence_semantics"] != "mean_detector_score_not_calibrated_probability" || payload["privacy_coverage"] == nil || payload["recognition_rate_status"] != "not_evaluated_ground_truth_required" {
		t.Fatalf("image metrics must distinguish detector score and unavailable recognition rate: %#v", payload)
	}
}

func TestImageDeIdentificationRejectsMismatchedContentType(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := multimodalRouter(true)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, newImageRequest(t, "image/jpeg", testPNG(t)))
	if response.Code != http.StatusUnsupportedMediaType {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
}

func TestPCMPrivacyAnalysisReturnsMetricsWithoutPCMAudio(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := multimodalRouter(true)
	payload := map[string]interface{}{
		"encoding":    "pcm_s16le",
		"sample_rate": 16000,
		"pcm_base64":  base64.StdEncoding.EncodeToString(testPCM16LE(16000, 300)),
	}
	body, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	request := httptest.NewRequest(http.MethodPost, "/audio", bytes.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	router.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
	}
	var result map[string]interface{}
	if err := json.Unmarshal(response.Body.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result["execution_mode"] != "memory_only" || result["raw_pcm_returned"] != false || result["raw_pcm_persisted"] != false {
		t.Fatalf("unsafe audio response: %#v", result)
	}
	transform, ok := result["transform"].(map[string]interface{})
	if !ok || transform["output_retained"] != false || transform["output_returned"] != false {
		t.Fatalf("missing no-retention evidence: %#v", result["transform"])
	}
	if bytes.Contains(response.Body.Bytes(), []byte(payload["pcm_base64"].(string))) {
		t.Fatalf("response must not echo raw PCM")
	}
}

func TestPCMPrivacyAnalysisRejectsCodecAndDurationOutsideLimits(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := multimodalRouter(true)
	for _, test := range []struct {
		name     string
		encoding string
		rate     int
		pcm      []byte
	}{
		{name: "unsupported codec", encoding: "wav", rate: 16000, pcm: testPCM16LE(16000, 100)},
		{name: "duration", encoding: "pcm_s16le", rate: 8000, pcm: testPCM16LE(8000, maxPCMDurationSeconds*1000+1)},
	} {
		t.Run(test.name, func(t *testing.T) {
			body, err := json.Marshal(map[string]interface{}{
				"encoding": test.encoding, "sample_rate": test.rate,
				"pcm_base64": base64.StdEncoding.EncodeToString(test.pcm),
			})
			if err != nil {
				t.Fatal(err)
			}
			request := httptest.NewRequest(http.MethodPost, "/audio", bytes.NewReader(body))
			request.Header.Set("Content-Type", "application/json")
			response := httptest.NewRecorder()
			router.ServeHTTP(response, request)
			if response.Code != http.StatusUnsupportedMediaType && response.Code != http.StatusRequestEntityTooLarge {
				t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
			}
		})
	}
}

func newImageRequest(t *testing.T, contentType string, imageBytes []byte) *http.Request {
	t.Helper()
	var body bytes.Buffer
	writer := multipart.NewWriter(&body)
	part, err := writer.CreatePart(textprotoMIMEHeader("image", "sample.png", contentType))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := part.Write(imageBytes); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	request := httptest.NewRequest(http.MethodPost, "/image", &body)
	request.Header.Set("Content-Type", writer.FormDataContentType())
	return request
}

func textprotoMIMEHeader(field, filename, contentType string) textproto.MIMEHeader {
	return textproto.MIMEHeader{
		"Content-Disposition": {`form-data; name="` + field + `"; filename="` + filename + `"`},
		"Content-Type":        {contentType},
	}
}

func testPNG(t *testing.T) []byte {
	t.Helper()
	img := image.NewRGBA(image.Rect(0, 0, 32, 32))
	for y := 0; y < 32; y++ {
		for x := 0; x < 32; x++ {
			img.Set(x, y, color.RGBA{R: uint8(x * 7), G: uint8(y * 7), B: 100, A: 255})
		}
	}
	var buffer bytes.Buffer
	if err := png.Encode(&buffer, img); err != nil {
		t.Fatal(err)
	}
	return buffer.Bytes()
}

func testPCM16LE(sampleRate, durationMilliseconds int) []byte {
	samples := sampleRate * durationMilliseconds / 1000
	payload := make([]byte, samples*2)
	for index := 0; index < samples; index++ {
		value := int16(math.Sin(2*math.Pi*220*float64(index)/float64(sampleRate)) * 12000)
		binary.LittleEndian.PutUint16(payload[index*2:], uint16(value))
	}
	return payload
}
