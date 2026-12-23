// Package agentic_beta contains the experimental agent-oriented context service.
//
// The implementation depends on services.UnifiedSimilarityService, which is only
// built with cgo (it links the FastEmbed/ONNX runtime). Keeping a tag-free file in
// the package ensures `go build ./...` still succeeds when CGO is disabled.
package agentic_beta
