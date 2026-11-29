package audio

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"time"
)

// ErrASRUnavailable means that no local speech-to-text provider has been
// configured. It is deliberately distinct from a configured provider failing
// so callers can expose an honest, actionable runtime status.
var ErrASRUnavailable = errors.New("local ASR provider is not configured")

// ASRProvider is intentionally small so a local Whisper-compatible process
// and a deterministic test double can share the audio ingest contract.
type ASRProvider interface {
	Transcribe(ctx context.Context, pcm []byte, sampleRate int) (string, error)
}

// EnvASRProvider invokes a local executable through stdin. The raw PCM bytes
// never touch disk. WHISPER_ASR_COMMAND is an executable path and
// WHISPER_ASR_ARGS is an optional whitespace-separated argument list. The
// process must write the transcript to stdout.
type EnvASRProvider struct {
	CommandEnv string
	ArgsEnv    string
	TimeoutEnv string
}

func NewEnvASRProvider() *EnvASRProvider {
	return &EnvASRProvider{
		CommandEnv: "WHISPER_ASR_COMMAND",
		ArgsEnv:    "WHISPER_ASR_ARGS",
		TimeoutEnv: "WHISPER_ASR_TIMEOUT_MS",
	}
}

func (p *EnvASRProvider) Transcribe(ctx context.Context, pcm []byte, sampleRate int) (string, error) {
	if p == nil {
		return "", ErrASRUnavailable
	}
	command := strings.TrimSpace(os.Getenv(p.CommandEnv))
	if command == "" {
		return "", ErrASRUnavailable
	}
	if len(pcm) == 0 || sampleRate <= 0 {
		return "", fmt.Errorf("invalid audio input")
	}

	timeout := 10 * time.Second
	if value := strings.TrimSpace(os.Getenv(p.TimeoutEnv)); value != "" {
		if milliseconds, err := strconv.Atoi(value); err == nil && milliseconds > 0 {
			timeout = time.Duration(milliseconds) * time.Millisecond
		}
	}
	callCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	args := strings.Fields(os.Getenv(p.ArgsEnv))
	cmd := exec.CommandContext(callCtx, command, args...)
	cmd.Stdin = bytes.NewReader(pcm)
	cmd.Env = append(os.Environ(), "ASR_SAMPLE_RATE="+strconv.Itoa(sampleRate))
	output, err := cmd.StdoutPipe()
	if err != nil {
		return "", fmt.Errorf("start ASR provider: %w", err)
	}
	if err := cmd.Start(); err != nil {
		return "", fmt.Errorf("start ASR provider: %w", err)
	}
	// Keep provider output bounded; an ASR process must not turn the request
	// into an unbounded memory allocation.
	transcript, readErr := io.ReadAll(io.LimitReader(output, (64<<10)+1))
	outputTooLarge := len(transcript) > 64<<10
	if outputTooLarge && cmd.Process != nil {
		_ = cmd.Process.Kill()
	}
	waitErr := cmd.Wait()
	if callCtx.Err() != nil {
		return "", fmt.Errorf("ASR provider timeout: %w", callCtx.Err())
	}
	if readErr != nil {
		return "", fmt.Errorf("read ASR output: %w", readErr)
	}
	if outputTooLarge {
		return "", fmt.Errorf("ASR provider output exceeds limit")
	}
	if waitErr != nil {
		return "", fmt.Errorf("ASR provider failed")
	}
	text := strings.TrimSpace(string(transcript))
	if text == "" {
		return "", fmt.Errorf("ASR provider returned empty transcript")
	}
	return text, nil
}
