package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// Sandbox levels reported honestly in every result and audit record.
const (
	SandboxLevelProcessEnvIsolated = "process_env_isolated"
	SandboxLevelContainerIsolated  = "container_network_isolated"
)

type SandboxRequest struct {
	Argv      []string `json:"argv"`      // 可执行文件 + 参数数组；拒绝经 shell 拼接
	Workdir   string   `json:"workdir"`   // 相对工作区根目录
	TimeoutMS int      `json:"timeout_ms"`
}

type SandboxResult struct {
	Success         bool    `json:"success"`
	ExitCode        int     `json:"exit_code"`
	Stdout          string  `json:"stdout"`
	Stderr          string  `json:"stderr"`
	TimedOut        bool    `json:"timed_out"`
	OutputTruncated bool    `json:"output_truncated"`
	SandboxLevel    string  `json:"sandbox_level"`
	FallbackReason  string  `json:"fallback_reason,omitempty"`
	DurationMS      float64 `json:"duration_ms"`
}

type SandboxRunner struct {
	workspaceRoot string
	// AllowedSubcommands: 可执行文件基名 → 允许的首参数子命令白名单（空列表表示允许任意首参数）。
	allowedSubcommands map[string][]string
	dockerImage        string
	dockerBinary       string
	maxOutputBytes     int
	defaultTimeout     time.Duration

	mu              sync.Mutex
	dockerCheckedAt time.Time
	dockerAvailable bool
}

func NewSandboxRunner(workspaceRoot string) *SandboxRunner {
	r := &SandboxRunner{
		workspaceRoot: workspaceRoot,
		allowedSubcommands: map[string][]string{
			"go":   {"test", "vet", "build", "version"},
			"git":  {"status", "diff", "log"},
		},
		dockerBinary:   "docker",
		maxOutputBytes: 65536,
		defaultTimeout: 10 * time.Second,
	}
	// 可选容器隔离：显式配置 AGENT_SANDBOX_DOCKER_IMAGE 后，沙箱命令在 Docker
	// 断网只读容器内执行（--network none --read-only --cap-drop ALL）；未配置时
	// 保持进程级环境隔离。守护进程不可用时仍显式回退并记录 FallbackReason。
	if image := strings.TrimSpace(os.Getenv("AGENT_SANDBOX_DOCKER_IMAGE")); image != "" {
		r.SetDocker(image)
	}
	return r
}

func (r *SandboxRunner) SetAllowedSubcommands(mapping map[string][]string) {
	if mapping != nil {
		r.allowedSubcommands = mapping
	}
}

func (r *SandboxRunner) SetDocker(image string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.dockerImage = strings.TrimSpace(image)
	r.dockerCheckedAt = time.Time{}
}

func (r *SandboxRunner) allowed(bin string, args []string) bool {
	subs, ok := r.allowedSubcommands[bin]
	if !ok {
		return false
	}
	if len(subs) == 0 {
		return true
	}
	if len(args) < 2 {
		return false
	}
	for _, sub := range subs {
		if args[1] == sub {
			return true
		}
	}
	return false
}

type limitedBuffer struct {
	buf       bytes.Buffer
	limit     int
	truncated bool
	onFull    func()
	fired     bool
}

func (b *limitedBuffer) Write(p []byte) (int, error) {
	remaining := b.limit - b.buf.Len()
	if remaining > 0 {
		if len(p) <= remaining {
			b.buf.Write(p)
		} else {
			b.buf.Write(p[:remaining])
			b.truncated = true
		}
	} else {
		b.truncated = true
	}
	if b.truncated && !b.fired && b.onFull != nil {
		b.fired = true
		b.onFull()
	}
	return len(p), nil
}

func (r *SandboxRunner) cleanEnv(workdir string) []string {
	env := []string{}
	pathVal := os.Getenv("PATH")
	if pathVal == "" {
		pathVal = "/usr/bin:/bin"
	}
	env = append(env, "PATH="+pathVal, "LANG=C", "HOME="+workdir)
	if windir := os.Getenv("SYSTEMROOT"); windir != "" {
		env = append(env, "SYSTEMROOT="+windir)
	}
	// Never inherit host secrets: allow only non-secret operational vars.
	for _, key := range []string{"GOFLAGS", "GOPATH", "GOCACHE", "GOMODCACHE", "CI", "TZ", "TMPDIR", "TEMP", "TMP"} {
		if value, ok := os.LookupEnv(key); ok && !strings.Contains(strings.ToUpper(key), "TOKEN") {
			if strings.ToUpper(key) == "GOCACHE" || strings.ToUpper(key) == "TMPDIR" {
				continue // 重定向到沙箱内部目录，避免污染宿主机任意路径
			}
			env = append(env, key+"="+value)
		}
	}
	env = append(env, "GOCACHE="+filepath.Join(workdir, ".sandbox-gocache"))
	return env
}

func (r *SandboxRunner) checkDocker(ctx context.Context) bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	if time.Since(r.dockerCheckedAt) < 30*time.Second {
		return r.dockerAvailable
	}
	checkCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	err := exec.CommandContext(checkCtx, r.dockerBinary, "info", "--format", "{{.ServerVersion}}").Run()
	r.dockerAvailable = err == nil
	r.dockerCheckedAt = time.Now()
	return r.dockerAvailable
}

func (r *SandboxRunner) Run(ctx context.Context, req SandboxRequest) (SandboxResult, error) {
	started := time.Now()
	base := SandboxResult{ExitCode: -1, SandboxLevel: SandboxLevelProcessEnvIsolated}
	if len(req.Argv) == 0 {
		return base, ErrToolArgumentInvalid
	}
	bin := strings.TrimSuffix(filepath.Base(req.Argv[0]), ".exe")
	if !r.allowed(bin, req.Argv) {
		return base, fmt.Errorf("%w: command %q with given subcommand is not in sandbox allowlist", ErrToolNotAllowed, bin)
	}
	absRoot, err := filepath.Abs(r.workspaceRoot)
	if err != nil {
		return base, err
	}
	workdir := absRoot
	if strings.TrimSpace(req.Workdir) != "" {
		candidate, err := filepath.Abs(filepath.Join(absRoot, filepath.FromSlash(req.Workdir)))
		if err != nil {
			return base, err
		}
		rel, relErr := filepath.Rel(absRoot, candidate)
		if relErr != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(os.PathSeparator)) {
			return base, ErrToolPathDenied
		}
		info, statErr := os.Stat(candidate)
		if statErr != nil || !info.IsDir() {
			return base, ErrToolPathDenied
		}
		workdir = candidate
	}
	timeout := r.defaultTimeout
	if req.TimeoutMS > 0 && req.TimeoutMS <= 60000 {
		timeout = time.Duration(req.TimeoutMS) * time.Millisecond
	}
	execCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	r.mu.Lock()
	image := r.dockerImage
	r.mu.Unlock()
	var cmd *exec.Cmd
	level := SandboxLevelProcessEnvIsolated
	fallback := ""
	if image != "" && r.checkDocker(ctx) {
		level = SandboxLevelContainerIsolated
		dockerArgs := []string{
			"run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL",
			"--security-opt", "no-new-privileges", "--pids-limit", "64", "--memory", "256m",
			"-v", filepath.ToSlash(workdir) + ":/workspace:rw", "-w", "/workspace", image,
		}
		dockerArgs = append(dockerArgs, req.Argv...)
		cmd = exec.CommandContext(execCtx, r.dockerBinary, dockerArgs...)
		cmd.Env = []string{"PATH=" + os.Getenv("PATH"), "DOCKER_HOST=" + os.Getenv("DOCKER_HOST")}
	} else {
		if image != "" {
			fallback = "docker_daemon_unavailable_fallback_to_" + SandboxLevelProcessEnvIsolated
		}
		cmd = exec.CommandContext(execCtx, req.Argv[0], req.Argv[1:]...)
		cmd.Dir = workdir
		cmd.Env = r.cleanEnv(workdir)
	}

	stdout := &limitedBuffer{limit: r.maxOutputBytes}
	stderr := &limitedBuffer{limit: r.maxOutputBytes}
	stdout.onFull = func() { _ = cmd.Process.Kill() }
	stderr.onFull = func() { _ = cmd.Process.Kill() }
	cmd.Stdout, cmd.Stderr = stdout, stderr
	if err := cmd.Start(); err != nil {
		return SandboxResult{}, err
	}
	waitErr := cmd.Wait()
	base.DurationMS = float64(time.Since(started).Microseconds()) / 1000
	base.Stdout, base.Stderr = stdout.buf.String(), stderr.buf.String()
	base.OutputTruncated = stdout.truncated || stderr.truncated
	base.SandboxLevel = level
	base.FallbackReason = fallback
	base.ExitCode = cmd.ProcessState.ExitCode()
	base.TimedOut = errors.Is(execCtx.Err(), context.DeadlineExceeded)
	base.Success = waitErr == nil && !base.TimedOut && !base.OutputTruncated && base.ExitCode == 0
	return base, nil
}

func sandboxOutputString(res SandboxResult) string {
	payload, _ := json.Marshal(res)
	return string(payload)
}
