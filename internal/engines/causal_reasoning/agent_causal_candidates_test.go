package causal_reasoning

import (
	"context"
	"testing"
)

func TestAgentExplicitCausalCandidates(t *testing.T) {
	cases := []struct{ text, object, mediator, property, result string }{
		{"Agent Atlas: expired credential caused authorization failure, which caused job cancellation.", "Agent Atlas", "expired credential", "authorization failure", "job cancellation"},
		{"tool_mail: remote timeout led to delivery failure, therefore caused retry queued.", "tool_mail", "remote timeout", "delivery failure", "retry queued"},
		{"任务代理甲：凭证过期导致授权失败，进而造成任务中止。", "任务代理甲", "凭证过期", "授权失败", "任务中止"},
	}
	for _, c := range cases {
		t.Run(c.object, func(t *testing.T) {
			got := extractAgentCausalCandidates(c.text)
			if len(got) != 1 {
				t.Fatalf("candidates=%+v", got)
			}
			r := got[0]
			if r.Object != c.object || r.Mediator != c.mediator || r.Property != c.property || r.Result != c.result {
				t.Fatalf("relation=%+v", r)
			}
			source := []rune(c.text)
			for _, span := range r.EvidenceSpans {
				if string(source[span.Start:span.End]) != span.Text {
					t.Fatalf("invalid rune span=%+v", span)
				}
			}
			if len(r.EvidenceSpans) != 4 {
				t.Fatalf("spans=%+v", r.EvidenceSpans)
			}
		})
	}
}

func TestAgentCausalCandidatesRejectUnsupportedEdges(t *testing.T) {
	for _, text := range []string{
		"agent_00 observed policy conflict; risk score increased, so a review task created.",
		"Agent A: expired credential did not cause authorization failure, which caused job cancellation.",
		"Agent A: expired credential caused no authorization failure, which caused job cancellation.",
		"Agent A: if expired credential caused authorization failure, which caused job cancellation.",
		"Agent A: expired credential might cause authorization failure, which caused job cancellation.",
		"Agent A: expired credential caused authorization failure, which caused job cancellation before the credential expired.",
		"Agent A: expired credential caused authorization failure.",
		"Agent A: credential, authorization and job are mentioned together.",
		"任务代理甲：凭证过期未导致授权失败，进而造成任务中止。",
	} {
		if got := extractAgentCausalCandidates(text); len(got) != 0 {
			t.Fatalf("unsupported text %q produced %+v", text, got)
		}
	}
}

func TestAgentCausalMultipleCandidatesAndExactCacheScope(t *testing.T) {
	text := "Agent A: stale key caused denied access, which caused task stopped. 工具乙：配额耗尽导致响应失败，进而造成任务暂停。"
	if got := extractAgentCausalCandidates(text); len(got) != 2 {
		t.Fatalf("candidates=%+v", got)
	}
	ex := NewEntityExtractor(nil)
	for _, source := range []string{"Agent A: stale key caused denied access, which caused task stopped.", "Agent A:  stale key caused denied access, which caused task stopped."} {
		got, _, err := ex.ExtractWithExecution(context.Background(), source, true, false, false)
		if err != nil || len(got) != 1 {
			t.Fatalf("relations=%+v err=%v", got, err)
		}
		for _, span := range got[0].EvidenceSpans {
			if string([]rune(source)[span.Start:span.End]) != span.Text {
				t.Fatalf("cached wrong source span=%+v", span)
			}
		}
	}
}

func TestAgentLLMRejectsSourceUnsupportedCausalEdges(t *testing.T) {
	r := LLMExtractionResult{Object: "Agent A", Mediator: "stale key", Property: "access failure", Result: "job stopped"}
	for _, source := range []string{
		"Agent A observed stale key; access failure, so job stopped.",
		"Agent A: stale key did not cause access failure, which caused job stopped.",
		"Agent A: stale key caused access failure, which caused job stopped before its cause.",
	} {
		if _, _, ok := normalizeLLMExtraction(source, r); ok {
			t.Fatalf("model accepted unsupported source %q", source)
		}
	}
	if _, _, ok := normalizeLLMExtraction("Agent A: stale key caused access failure, which caused job stopped.", r); !ok {
		t.Fatal("explicit source rejected")
	}
}
