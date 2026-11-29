package api

import (
	"bytes"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	"image/color"
	_ "image/jpeg"
	"image/png"
	"io"
	"math"
	"mime"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/contextkeeper/service/internal/multimodal/audio"
	"github.com/contextkeeper/service/internal/multimodal/vision"
	"github.com/gin-gonic/gin"
)

const (
	// The image handler deliberately has a small in-memory ceiling. It never
	// calls ParseMultipartForm, which may spill an upload to a temp directory.
	maxMultimodalImageBytes  int64 = 5 << 20
	maxMultimodalImagePixels       = 8_000_000
	maxPCMBytes              int64 = 512 << 10
	maxPCMDurationSeconds          = 5
	minPCMSampleRate               = 8_000
	maxPCMSampleRate               = 48_000
)

var supportedMultimodalImageTypes = map[string]struct{}{
	"image/jpeg": {},
	"image/png":  {},
}

// PCMPrivacyAnalysisRequest accepts one in-memory, mono, little-endian PCM16
// signal. The API intentionally does not accept file paths, WAV/MP3 uploads,
// speaker IDs, or arbitrary codec declarations.
type PCMPrivacyAnalysisRequest struct {
	PCMBase64  string `json:"pcm_base64" binding:"required"`
	SampleRate int    `json:"sample_rate" binding:"required"`
	Encoding   string `json:"encoding" binding:"required"`
}

// AudioTranscribeIngestRequest is the opt-in bridge from a privacy-processed
// audio input into the generic Agent memory pipeline. Only the transcript and
// its provenance hash are passed downstream; PCM is never persisted.
type AudioTranscribeIngestRequest struct {
	PCMPrivacyAnalysisRequest
	SessionID       string                 `json:"session_id" binding:"required,max=256"`
	AgentID         string                 `json:"agent_id,omitempty,max=256"`
	DocID           string                 `json:"doc_id,omitempty,max=256"`
	SourceType      string                 `json:"source_type,omitempty,max=64"`
	RetentionPolicy string                 `json:"retention_policy,omitempty,max=64"`
	Persist         bool                   `json:"persist,omitempty"`
	Metadata        map[string]interface{} `json:"metadata,omitempty"`
}

// RegisterCompetitionMultimodalRoutes mounts privacy processing only below
// the authenticated competition API group. The handlers also verify identity
// so moving a route cannot accidentally make processing public.
func (h *Handler) RegisterCompetitionMultimodalRoutes(group *gin.RouterGroup) {
	multimodal := group.Group("/v1/multimodal")
	multimodal.POST("/image/deidentify", h.HandleImageDeIdentification)
	multimodal.POST("/image/deidentify-ingest", h.HandleImageDeidentifyIngest)
	multimodal.POST("/image/fixture-evaluation", h.HandleImageFixtureEvaluation)
	multimodal.POST("/audio/privacy-analysis", h.HandlePCMPrivacyAnalysis)
	multimodal.POST("/audio/transcribe-ingest", h.HandleAudioTranscribeAndIngest)
}

// HandleImageFixtureEvaluation runs the configured detector against a small,
// deterministic synthetic fixture set. These numbers are useful for a demo
// and regression checks only; they are not representative face-recognition
// accuracy and must not be reported as a real-world benchmark.
func (h *Handler) HandleImageFixtureEvaluation(c *gin.Context) {
	const stage = "image_fixture_evaluation"
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	started := time.Now()
	const positiveCount, negativeCount = 4, 4
	tp, fp, tn, fn := 0, 0, 0, 0
	scoreSum, scoreCount := 0.0, 0
	methods := make(map[string]struct{})
	degradedSamples := 0
	hash := sha256.New()

	for i := 0; i < positiveCount+negativeCount; i++ {
		positive := i < positiveCount
		img := syntheticSensitiveFixture(i, positive)
		label := byte('0')
		if positive {
			label = '1'
		}
		_, _ = hash.Write([]byte{label})
		_, _ = hash.Write(img.Pix)
		result, err := vision.DetectSensitiveRegions(img)
		if err != nil {
			writeMultimodalError(c, stage, http.StatusInternalServerError, fmt.Errorf("fixture detector failed: %w", err))
			return
		}
		predicted := false
		for _, region := range result.Regions {
			if region.Kind != vision.KindQRCode {
				continue
			}
			predicted = true
			scoreSum += region.Score
			scoreCount++
			methods[string(region.Method)] = struct{}{}
		}
		if result.Degraded {
			degradedSamples++
		}
		for _, method := range result.Methods {
			methods[string(method)] = struct{}{}
		}
		switch {
		case positive && predicted:
			tp++
		case positive:
			fn++
		case predicted:
			fp++
		default:
			tn++
		}
	}

	accuracy := safeMetricRatio(tp+tn, positiveCount+negativeCount)
	precision := safeMetricRatio(tp, tp+fp)
	recall := safeMetricRatio(tp, tp+fn)
	f1 := 0.0
	if precision+recall > 0 {
		f1 = 2 * precision * recall / (precision + recall)
	}
	var meanScore *float64
	if scoreCount > 0 {
		value := scoreSum / float64(scoreCount)
		meanScore = &value
	}
	methodList := make([]string, 0, len(methods))
	for method := range methods {
		methodList = append(methodList, method)
	}
	sort.Strings(methodList)
	c.JSON(http.StatusOK, gin.H{
		"success": true, "trace_id": competitionTraceID(c), "stage": stage,
		"status": "synthetic_demo_only", "evidence_level": "controlled_synthetic_fixture",
		"dataset":          gin.H{"name": "synthetic_qr_fixture_v1", "sha256": fmt.Sprintf("%x", hash.Sum(nil)), "samples": positiveCount + negativeCount, "positive": positiveCount, "negative": negativeCount, "target": "qr_code_region_presence"},
		"metrics":          gin.H{"accuracy": accuracy, "precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "tn": tn, "fn": fn, "mean_detector_score": meanScore, "score_semantics": "ranking_score_not_calibrated_probability"},
		"detector_methods": methodList, "degraded_samples": degradedSamples,
		"limitations": []string{"正样本为合成棋盘格二维码代理图形，不是真实二维码或人脸", "指标只代表该小型合成集上的二维码区域识别", "不得作为真实场景识别率或正式比赛准确率"},
		"latency_ms":  durationMilliseconds(time.Since(started)),
	})
}

func syntheticSensitiveFixture(index int, positive bool) *image.RGBA {
	const width, height = 96, 96
	img := image.NewRGBA(image.Rect(0, 0, width, height))
	backgrounds := []color.RGBA{{R: 34, G: 55, B: 78, A: 255}, {R: 42, G: 63, B: 87, A: 255}}
	background := backgrounds[index%len(backgrounds)]
	for y := 0; y < height; y++ {
		for x := 0; x < width; x++ {
			img.SetRGBA(x, y, background)
		}
	}
	if !positive {
		return img
	}
	if positive {
		blockSize := 3 + index%2
		for y := 12; y < height-12; y++ {
			for x := 12; x < width-12; x++ {
				if ((x-12)/blockSize+(y-12)/blockSize)%2 == 0 {
					img.SetRGBA(x, y, color.RGBA{R: 8, G: 8, B: 8, A: 255})
				} else {
					img.SetRGBA(x, y, color.RGBA{R: 248, G: 248, B: 248, A: 255})
				}
			}
		}
	}
	return img
}

func safeMetricRatio(numerator, denominator int) float64 {
	if denominator == 0 {
		return 0
	}
	return float64(numerator) / float64(denominator)
}

// HandleImageDeIdentification processes a supplied JPEG or PNG in memory and
// returns only the de-identified derivative. The route must be registered in
// the JWT-protected API group; this method also checks the injected identity so
// it remains safe when embedded in a different router.
func (h *Handler) HandleImageDeIdentification(c *gin.Context) {
	const stage = "image_deidentification"
	userID, ok := getAuthenticatedUserID(c)
	if !ok {
		return
	}

	started := time.Now()
	payload, declaredType, sessionID, persist, err := readMultimodalImageUpload(c)
	if err != nil {
		writeMultimodalError(c, stage, http.StatusBadRequest, err)
		return
	}
	sniffedType := http.DetectContentType(payload)
	if _, ok := supportedMultimodalImageTypes[sniffedType]; !ok {
		writeMultimodalError(c, stage, http.StatusUnsupportedMediaType, fmt.Errorf("unsupported image content type %q", sniffedType))
		return
	}
	if declaredType != "" && declaredType != sniffedType {
		writeMultimodalError(c, stage, http.StatusUnsupportedMediaType, fmt.Errorf("declared image content type does not match decoded content"))
		return
	}

	config, _, err := image.DecodeConfig(bytes.NewReader(payload))
	if err != nil {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("invalid image: %w", err))
		return
	}
	if config.Width <= 0 || config.Height <= 0 || config.Width > 4096 || config.Height > 4096 || config.Width*config.Height > maxMultimodalImagePixels {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("image dimensions exceed the in-memory processing limit"))
		return
	}

	img, _, err := image.Decode(bytes.NewReader(payload))
	if err != nil {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("decode image: %w", err))
		return
	}
	result, detection, err := vision.DeIdentifyImage(img, vision.DefaultPolicy())
	if err != nil {
		writeMultimodalError(c, stage, http.StatusInternalServerError, fmt.Errorf("de-identification failed: %w", err))
		return
	}

	var encoded bytes.Buffer
	if err := png.Encode(&encoded, result.Image); err != nil {
		writeMultimodalError(c, stage, http.StatusInternalServerError, fmt.Errorf("encode de-identified image: %w", err))
		return
	}
	if int64(encoded.Len()) > maxMultimodalImageBytes {
		writeMultimodalError(c, stage, http.StatusRequestEntityTooLarge, fmt.Errorf("de-identified image exceeds response limit"))
		return
	}

	regions := make([]gin.H, 0, len(detection.Regions))
	confidenceSum := 0.0
	appliedRegions := make([]vision.Region, 0, len(result.Applied))
	for _, region := range detection.Regions {
		confidenceSum += region.Score
		regions = append(regions, gin.H{
			"kind":   region.Kind,
			"x":      region.X,
			"y":      region.Y,
			"width":  region.W,
			"height": region.H,
			"score":  region.Score,
			"method": region.Method,
		})
	}
	for _, applied := range result.Applied {
		if applied.Changed {
			appliedRegions = append(appliedRegions, applied.Region)
		}
	}
	var meanDetectionScore *float64
	if len(detection.Regions) > 0 {
		value := confidenceSum / float64(len(detection.Regions))
		meanDetectionScore = &value
	}
	privacyCoverage := 0.0
	if imageArea := img.Bounds().Dx() * img.Bounds().Dy(); imageArea > 0 {
		privacyCoverage = regionCoverage(appliedRegions, img.Bounds())
	}

	inputHash := sha256.Sum256(payload)
	derivativeHash := sha256.Sum256(encoded.Bytes())
	artifactID := ""
	derivativePersisted := false
	if persist {
		if sessionID == "" || h == nil || h.contextService == nil || h.contextService.SessionStore() == nil {
			writeMultimodalError(c, stage, http.StatusServiceUnavailable, fmt.Errorf("owned session storage is unavailable"))
			return
		}
		owner, ownerErr := h.contextService.SessionStore().GetSessionOwner(sessionID)
		if ownerErr != nil || owner != userID {
			writeCompetitionError(c, http.StatusForbidden, stage, "session is not owned by authenticated user")
			return
		}
		if h.auditChain == nil || h.auditChain.ValidateWritable() != nil {
			writeCompetitionUnavailable(c, stage, "durable audit chain is unavailable; image derivative was not persisted")
			return
		}
		if h.appendRuntimeAudit(c, stage, "derivative_persist_requested", map[string]interface{}{"session_id": sessionID, "input_sha256": fmt.Sprintf("%x", inputHash[:]), "derivative_sha256": fmt.Sprintf("%x", derivativeHash[:])}) == "" {
			writeCompetitionUnavailable(c, stage, "audit append failed; image derivative was not persisted")
			return
		}
		artifactID, _, err = h.contextService.SessionStore().SaveSessionImageDerivative(sessionID, encoded.Bytes())
		if err != nil {
			writeMultimodalError(c, stage, http.StatusInternalServerError, fmt.Errorf("persist de-identified derivative: %w", err))
			return
		}
		derivativePersisted = true
	}
	executionMode := "memory_only"
	if derivativePersisted {
		executionMode = "memory_only_derivative_persisted"
	}
	response := gin.H{
		"success":                     true,
		"trace_id":                    competitionTraceID(c),
		"stage":                       stage,
		"status":                      "ok",
		"execution_mode":              executionMode,
		"input_sha256":                fmt.Sprintf("%x", inputHash[:]),
		"input_content_type":          sniffedType,
		"input_size_bytes":            len(payload),
		"deidentified_image":          "data:image/png;base64," + base64.StdEncoding.EncodeToString(encoded.Bytes()),
		"output_content_type":         "image/png",
		"regions":                     regions,
		"detected_region_count":       len(detection.Regions),
		"applied_region_count":        len(result.Applied),
		"detection_confidence":        meanDetectionScore,
		"confidence_semantics":        "mean_detector_score_not_calibrated_probability",
		"detection_confidence_status": map[bool]string{true: "available", false: "no_regions_detected"}[len(detection.Regions) > 0],
		"privacy_coverage":            privacyCoverage,
		"recognition_rate":            nil,
		"recognition_rate_status":     "not_evaluated_ground_truth_required",
		"detection_methods":           detection.Methods,
		"heuristic_degraded":          detection.Degraded,
		"detector_notes":              detection.Notes,
		"applied_regions":             len(result.Applied),
		"skipped_regions":             len(result.Skipped),
		"latency_ms":                  durationMilliseconds(time.Since(started)),
		"original_returned":           false,
		"persisted":                   derivativePersisted,
		"persist_requested":           persist,
		"derivative_sha256":           fmt.Sprintf("%x", derivativeHash[:]),
		"derivative_persisted":        derivativePersisted,
	}
	if artifactID != "" {
		response["artifact_id"] = artifactID
	}
	c.JSON(http.StatusOK, response)
}

// HandleImageDeidentifyIngest is an explicit alias for clients that persist a
// de-identified derivative. The original upload is processed in memory only.
func (h *Handler) HandleImageDeidentifyIngest(c *gin.Context) { h.HandleImageDeIdentification(c) }

// HandlePCMPrivacyAnalysis runs the existing signal-level privacy transform
// against a bounded PCM16 request. It returns metrics only: neither supplied
// PCM nor transformed PCM is retained or returned by this endpoint.
func (h *Handler) HandlePCMPrivacyAnalysis(c *gin.Context) {
	const stage = "pcm_privacy_analysis"
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}

	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, maxPCMBytes*2)
	var req PCMPrivacyAnalysisRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("invalid PCM request: %w", err))
		return
	}
	if strings.ToLower(strings.TrimSpace(req.Encoding)) != "pcm_s16le" {
		writeMultimodalError(c, stage, http.StatusUnsupportedMediaType, fmt.Errorf("encoding must be pcm_s16le"))
		return
	}
	if req.SampleRate < minPCMSampleRate || req.SampleRate > maxPCMSampleRate {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("sample_rate must be between %d and %d Hz", minPCMSampleRate, maxPCMSampleRate))
		return
	}

	raw, err := base64.StdEncoding.DecodeString(req.PCMBase64)
	if err != nil {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("pcm_base64 is not valid base64"))
		return
	}
	if len(raw) == 0 || len(raw)%2 != 0 || int64(len(raw)) > maxPCMBytes {
		writeMultimodalError(c, stage, http.StatusRequestEntityTooLarge, fmt.Errorf("PCM must contain an even number of at most %d bytes", maxPCMBytes))
		return
	}
	sampleCount := len(raw) / 2
	if sampleCount > req.SampleRate*maxPCMDurationSeconds {
		writeMultimodalError(c, stage, http.StatusRequestEntityTooLarge, fmt.Errorf("PCM duration must not exceed %d seconds", maxPCMDurationSeconds))
		return
	}

	pcm := make([]float64, sampleCount)
	for index := range pcm {
		pcm[index] = float64(int16(binary.LittleEndian.Uint16(raw[index*2:]))) / 32768.0
	}

	started := time.Now()
	before := audio.ExtractFeatures(pcm, req.SampleRate, 12)
	transformed, err := audio.Anonymize(pcm, req.SampleRate, audio.DefaultAnonymizeConfig())
	if err != nil {
		writeMultimodalError(c, stage, http.StatusInternalServerError, fmt.Errorf("PCM privacy transform failed: %w", err))
		return
	}
	after := audio.ExtractFeatures(transformed, req.SampleRate, 12)
	inputHash := sha256.Sum256(raw)

	melSimilarity := cosineSimilarity(before.MelEnergies, after.MelEnergies)
	c.JSON(http.StatusOK, gin.H{
		"success":        true,
		"trace_id":       competitionTraceID(c),
		"stage":          stage,
		"status":         "ok",
		"execution_mode": "memory_only",
		"input_sha256":   fmt.Sprintf("%x", inputHash[:]),
		"sample_rate_hz": req.SampleRate,
		"sample_count":   sampleCount,
		"duration_ms":    float64(sampleCount) * 1000 / float64(req.SampleRate),
		"transform": gin.H{
			"algorithm":           "f0_normalization_spectral_envelope",
			"applied":             true,
			"output_retained":     false,
			"output_returned":     false,
			"output_sample_count": len(transformed),
			"target_f0_hz":        audio.DefaultAnonymizeConfig().TargetF0,
			"formant_ratio":       audio.DefaultAnonymizeConfig().FormantRatio,
			"envelope_flattening": audio.DefaultAnonymizeConfig().EnvelopeFlattening,
		},
		"feature_summary": gin.H{
			"before": pcmFeatureSummary(before),
			"after":  pcmFeatureSummary(after),
		},
		"privacy_metrics": gin.H{
			"mel_energy_cosine_similarity": melSimilarity,
			"speaker_recognition_rate":     nil,
			"speaker_recognition_status":   "not_evaluated_requires_multi_speaker_labeled_set",
			"semantic_preservation_rate":   nil,
			"semantic_preservation_status": "not_evaluated_requires_asr_wer_cer",
		},
		"latency_ms":        durationMilliseconds(time.Since(started)),
		"persisted":         false,
		"raw_pcm_returned":  false,
		"raw_pcm_persisted": false,
	})
}

// HandleAudioTranscribeAndIngest performs local ASR in memory and then sends
// only the transcript through HandleMemoryIngest. A missing provider is a
// first-class 503 state (asr_unavailable), never a successful empty memory.
func (h *Handler) HandleAudioTranscribeAndIngest(c *gin.Context) {
	const stage = "audio_transcribe_ingest"
	if _, ok := getAuthenticatedUserID(c); !ok {
		return
	}
	if h.asrProvider == nil {
		writeASRStatus(c, http.StatusServiceUnavailable, stage, "asr_unavailable", "local ASR provider is not configured")
		return
	}
	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, maxPCMBytes*2+(32<<10))
	var req AudioTranscribeIngestRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("invalid audio ingest request: %w", err))
		return
	}
	if strings.ToLower(strings.TrimSpace(req.Encoding)) != "pcm_s16le" {
		writeMultimodalError(c, stage, http.StatusUnsupportedMediaType, fmt.Errorf("encoding must be pcm_s16le"))
		return
	}
	if req.SampleRate < minPCMSampleRate || req.SampleRate > maxPCMSampleRate {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("sample_rate must be between %d and %d Hz", minPCMSampleRate, maxPCMSampleRate))
		return
	}
	raw, err := base64.StdEncoding.DecodeString(req.PCMBase64)
	if err != nil || len(raw) == 0 || len(raw)%2 != 0 {
		writeMultimodalError(c, stage, http.StatusBadRequest, fmt.Errorf("pcm_base64 must contain non-empty PCM16 bytes"))
		return
	}
	if int64(len(raw)) > maxPCMBytes || len(raw)/2 > req.SampleRate*maxPCMDurationSeconds {
		writeMultimodalError(c, stage, http.StatusRequestEntityTooLarge, fmt.Errorf("PCM exceeds the in-memory processing limit"))
		return
	}

	transcript, err := h.asrProvider.Transcribe(c.Request.Context(), raw, req.SampleRate)
	if err != nil {
		if errors.Is(err, audio.ErrASRUnavailable) {
			writeASRStatus(c, http.StatusServiceUnavailable, stage, "asr_unavailable", err.Error())
		} else {
			writeASRStatus(c, http.StatusBadGateway, stage, "asr_failed", "local ASR provider failed")
		}
		return
	}
	transcript = strings.TrimSpace(transcript)
	if transcript == "" {
		writeASRStatus(c, http.StatusBadGateway, stage, "asr_empty", "local ASR provider returned no transcript")
		return
	}
	audioHash := sha256.Sum256(raw)
	metadata := make(map[string]interface{}, len(req.Metadata)+4)
	for key, value := range req.Metadata {
		metadata[key] = value
	}
	metadata["audio_input_sha256"] = fmt.Sprintf("%x", audioHash[:])
	metadata["audio_processing"] = "local_asr_transcript_only"
	metadata["asr_status"] = "transcribed_local"
	metadata["raw_pcm_persisted"] = false

	// Reuse the generic security and owner-scoped persistence path. The
	// transcript is the only content placed in the synthetic request body.
	c.Set("memory_internal_source", "local_asr")
	payload, err := json.Marshal(memoryIngestRequest{
		Content: transcript, AgentID: req.AgentID, SessionID: req.SessionID,
		DocID: req.DocID, SourceType: firstNonEmpty(req.SourceType, "audio_asr_transcript"),
		RetentionPolicy: req.RetentionPolicy, Persist: req.Persist, Metadata: metadata,
	})
	if err != nil {
		writeMultimodalError(c, stage, http.StatusInternalServerError, fmt.Errorf("build memory request: %w", err))
		return
	}
	c.Set("audio_asr_evidence", gin.H{
		"status": "transcribed_local", "input_sha256": fmt.Sprintf("%x", audioHash[:]),
		"raw_pcm_persisted": false, "persist_requested": req.Persist,
	})
	c.Request.Body = io.NopCloser(bytes.NewReader(payload))
	c.Request.ContentLength = int64(len(payload))
	h.HandleMemoryIngest(c)
}

func writeASRStatus(c *gin.Context, status int, stage, state, reason string) {
	c.JSON(status, gin.H{"success": false, "trace_id": competitionTraceID(c), "stage": stage, "status": state, "error": reason, "raw_pcm_persisted": false})
}

func firstNonEmpty(value, fallback string) string {
	if strings.TrimSpace(value) != "" {
		return value
	}
	return fallback
}

func readMultimodalImageUpload(c *gin.Context) ([]byte, string, string, bool, error) {
	contentType := c.GetHeader("Content-Type")
	mediaType, _, err := mime.ParseMediaType(contentType)
	if err != nil || !strings.EqualFold(mediaType, "multipart/form-data") {
		return nil, "", "", false, fmt.Errorf("Content-Type must be multipart/form-data")
	}
	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, maxMultimodalImageBytes+4096)
	reader, err := c.Request.MultipartReader()
	if err != nil {
		return nil, "", "", false, fmt.Errorf("invalid multipart request")
	}

	var payload []byte
	var declaredType string
	var sessionID string
	persist := false
	for {
		part, err := reader.NextPart()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, "", "", false, fmt.Errorf("read multipart upload: %w", err)
		}
		if part.FormName() == "session_id" && part.FileName() == "" {
			value, readErr := io.ReadAll(io.LimitReader(part, 257))
			if readErr != nil || len(value) > 256 {
				return nil, "", "", false, fmt.Errorf("invalid session_id")
			}
			sessionID = strings.TrimSpace(string(value))
			continue
		}
		if part.FormName() == "persist" && part.FileName() == "" {
			value, readErr := io.ReadAll(io.LimitReader(part, 8))
			if readErr != nil {
				return nil, "", "", false, fmt.Errorf("invalid persist flag")
			}
			persist, err = strconv.ParseBool(strings.TrimSpace(string(value)))
			if err != nil {
				return nil, "", "", false, fmt.Errorf("persist must be true or false")
			}
			continue
		}
		if part.FormName() != "image" || part.FileName() == "" {
			_, _ = io.Copy(io.Discard, io.LimitReader(part, 4096))
			continue
		}
		if payload != nil {
			return nil, "", "", false, fmt.Errorf("exactly one image upload is required")
		}
		payload, err = io.ReadAll(io.LimitReader(part, maxMultimodalImageBytes+1))
		if err != nil {
			return nil, "", "", false, fmt.Errorf("read image upload: %w", err)
		}
		if int64(len(payload)) > maxMultimodalImageBytes {
			return nil, "", "", false, fmt.Errorf("image exceeds %d byte limit", maxMultimodalImageBytes)
		}
		declaredType = strings.ToLower(strings.TrimSpace(part.Header.Get("Content-Type")))
	}
	if len(payload) == 0 {
		return nil, "", "", false, fmt.Errorf("multipart field image is required")
	}
	if declaredType != "" {
		declaredType, _, err = mime.ParseMediaType(declaredType)
		if err != nil {
			return nil, "", "", false, fmt.Errorf("invalid image content type")
		}
		if declaredType == "application/octet-stream" {
			// 表单/curl 默认的通用二进制声明等同于“未声明”，
			// 交由调用方按真实字节嗅探判断，避免合法 PNG 被拒绝。
			declaredType = ""
		} else if _, ok := supportedMultimodalImageTypes[declaredType]; !ok {
			return nil, "", "", false, fmt.Errorf("unsupported declared image content type %q", declaredType)
		}
	}
	return payload, declaredType, sessionID, persist, nil
}

func pcmFeatureSummary(features audio.VoiceFeatureVector) gin.H {
	return gin.H{
		"estimated_f0_hz":        features.F0,
		"spectral_centroid_hz":   features.Centroid,
		"detected_formant_count": len(features.Formants),
	}
}

func cosineSimilarity(a, b []float64) float64 {
	if len(a) == 0 || len(a) != len(b) {
		return 0
	}
	dot, normA, normB := 0.0, 0.0, 0.0
	for i := range a {
		dot += a[i] * b[i]
		normA += a[i] * a[i]
		normB += b[i] * b[i]
	}
	if normA == 0 || normB == 0 {
		return 0
	}
	return dot / (math.Sqrt(normA) * math.Sqrt(normB))
}

func regionCoverage(regions []vision.Region, bounds image.Rectangle) float64 {
	area := bounds.Dx() * bounds.Dy()
	if area <= 0 {
		return 0
	}
	rows := make([][]image.Point, bounds.Dy())
	for _, region := range regions {
		clipped, ok := region.Clip(bounds)
		if !ok {
			continue
		}
		for y := clipped.Y - bounds.Min.Y; y < clipped.Y-bounds.Min.Y+clipped.H; y++ {
			rows[y] = append(rows[y], image.Pt(clipped.X, clipped.X+clipped.W))
		}
	}
	covered := 0
	for _, intervals := range rows {
		if len(intervals) == 0 {
			continue
		}
		sort.Slice(intervals, func(i, j int) bool { return intervals[i].X < intervals[j].X })
		start, end := intervals[0].X, intervals[0].Y
		for _, interval := range intervals[1:] {
			if interval.X > end {
				covered += end - start
				start, end = interval.X, interval.Y
			} else if interval.Y > end {
				end = interval.Y
			}
		}
		covered += end - start
	}
	return float64(covered) / float64(area)
}

func durationMilliseconds(duration time.Duration) float64 {
	return float64(duration.Microseconds()) / 1000
}

func writeMultimodalError(c *gin.Context, stage string, status int, err error) {
	writeCompetitionError(c, status, stage, err.Error())
}
