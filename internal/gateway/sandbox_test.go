package gateway

import (
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"
	"time"
)

func runHighTool(t *testing.T, s *ToolApprovalService, tool, args string) (ToolExecutionResult, error) {
	t.Helper()
	intent, err := s.Create(ToolIntentRequest{Name: tool, Arguments: json.RawMessage(args), SessionID: "sbx-s", AgentID: "agent"}, "t", "w", "requester")
	if err != nil {
		return ToolExecutionResult{}, err
	}
	if _, err := s.Approve(intent.ID, "boss1"); err != nil {
		return ToolExecutionResult{}, err
	}
	approved, err := s.Approve(intent.ID, "boss2")
	if err != nil {
		return ToolExecutionResult{}, err
	}
	return s.Execute(intent.ID, "requester", approved.ExecutionToken)
}

func TestSandboxCommandRequiresDualApprovalAndStripsParentSecrets(t *testing.T) {
	t.Setenv("OPENAI_API_KEY", "sk-parent-should-never-leak-123456")
	s, err := NewToolApprovalService(t.TempDir(), time.Minute, map[string]string{"run_sandboxed_command": "high"})
	if err != nil {
		t.Fatal(err)
	}
	sb := NewSandboxRunner(s.root)
	sb.SetAllowedSubcommands(map[string][]string{"python": {"-c"}})
	s.SetSandbox(sb)
	res, err := runHighTool(t, s, "run_sandboxed_command", `{"argv":["python","-c","import os;print(os.environ.get('OPENAI_API_KEY','CLEAN'))"]}`)
	if err != nil {
		t.Fatal(err)
	}
	var sr SandboxResult
	if err := json.Unmarshal([]byte(res.Content), &sr); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(sr.Stdout, "sk-parent") || !strings.Contains(sr.Stdout, "CLEAN") {
		t.Fatalf("parent secret leaked into sandbox: %s", sr.Stdout)
	}
	if sr.SandboxLevel != SandboxLevelProcessEnvIsolated {
		t.Fatalf("unexpected sandbox level: %s", sr.SandboxLevel)
	}
}

func TestSandboxAllowlistAndTimeout(t *testing.T) {
	s, _ := NewToolApprovalService(t.TempDir(), time.Minute, map[string]string{"run_sandboxed_command": "high"})
	sb := NewSandboxRunner(s.root)
	sb.SetAllowedSubcommands(map[string][]string{"python": {"-c"}})
	s.SetSandbox(sb)
	s.SetExecutionTimeout(400 * time.Millisecond)
	// git push 不在白名单，必须拒绝并记 denied
	if _, err := runHighTool(t, s, "run_sandboxed_command", `{"argv":["git","push"]}`); !errors.Is(err, ErrToolNotAllowed) {
		t.Fatalf("git push should be rejected by allowlist: %v", err)
	}
	// 超时命令被强杀并记录 timeout
	res, err := runHighTool(t, s, "run_sandboxed_command", `{"argv":["python","-c","import time;time.sleep(5)"]}`)
	if !errors.Is(err, ErrToolTimeout) || res.Outcome != "timeout" {
		t.Fatalf("expected timeout outcome, got err=%v outcome=%s", err, res.Outcome)
	}
}

func TestSandboxDockerImageEnvWiring(t *testing.T) {
	t.Setenv("AGENT_SANDBOX_DOCKER_IMAGE", "")
	if sb := NewSandboxRunner(t.TempDir()); sb.dockerImage != "" {
		t.Fatalf("expected empty docker image by default, got %q", sb.dockerImage)
	}
	t.Setenv("AGENT_SANDBOX_DOCKER_IMAGE", "  golang:1.25-alpine  ")
	if sb := NewSandboxRunner(t.TempDir()); sb.dockerImage != "golang:1.25-alpine" {
		t.Fatalf("expected env docker image to be applied, got %q", sb.dockerImage)
	}
}

func TestSandboxDockerFallbackIsExplicitlyLabeled(t *testing.T) {
	s, err := NewToolApprovalService(t.TempDir(), time.Minute, map[string]string{"run_sandboxed_command": "high"})
	if err != nil {
		t.Fatal(err)
	}
	s.SetExecutionTimeout(20 * time.Second)
	sb := NewSandboxRunner(s.root)
	sb.SetAllowedSubcommands(map[string][]string{"go": {"version"}})
	sb.SetDocker("alpine:3")
	// 强制指向不存在的 docker 二进制，使回退测试不依赖宿主机 Docker 守护进程是否运行。
	sb.dockerBinary = "nonexistent-docker-binary-yian-fallback-test"
	s.SetSandbox(sb)
	res, err := runHighTool(t, s, "run_sandboxed_command", `{"argv":["go","version"]}`)
	if err != nil {
		t.Fatal(err)
	}
	var sr SandboxResult
	_ = json.Unmarshal([]byte(res.Content), &sr)
	if sr.SandboxLevel != SandboxLevelProcessEnvIsolated || sr.FallbackReason == "" || res.SandboxLevel != SandboxLevelProcessEnvIsolated {
		t.Fatalf("fallback must be explicitly labeled: %+v", sr)
	}
}

func TestSandboxContainerIsolationRunsWhenConfigured(t *testing.T) {
	image := strings.TrimSpace(os.Getenv("YIAN_TEST_DOCKER_IMAGE"))
	if image == "" {
		t.Skip("set YIAN_TEST_DOCKER_IMAGE (e.g. golang:1.25-alpine) to run real container sandbox test")
	}
	s, err := NewToolApprovalService(t.TempDir(), time.Minute, map[string]string{"run_sandboxed_command": "high"})
	if err != nil {
		t.Fatal(err)
	}
	s.SetExecutionTimeout(30 * time.Second)
	t.Setenv("AGENT_SANDBOX_DOCKER_IMAGE", image)
	sb := NewSandboxRunner(s.root)
	s.SetSandbox(sb)
	res, err := runHighTool(t, s, "run_sandboxed_command", `{"argv":["go","version"]}`)
	if err != nil {
		t.Fatal(err)
	}
	var sr SandboxResult
	if err := json.Unmarshal([]byte(res.Content), &sr); err != nil {
		t.Fatal(err)
	}
	if sr.SandboxLevel != SandboxLevelContainerIsolated || !sr.Success || sr.FallbackReason != "" {
		t.Fatalf("expected container_network_isolated execution, got %+v", sr)
	}
}
