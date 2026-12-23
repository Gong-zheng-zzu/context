#!/usr/bin/env python3
"""Offline contract checks for the competition console and launcher."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "web" / "competition_console.html"
LAUNCHER = ROOT / "experiments" / "scripts" / "run_competition_demo.ps1"
CONFIG = ROOT / "web" / "js" / "config.js"
AUDIT_HELPER = ROOT / "web" / "js" / "competition-audit.js"
AUTH_OVERRIDE = ROOT / "web" / "js" / "auth-security-override.js"
COMPOSE = ROOT / "docker-compose.yml"


class CompetitionConsoleContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.console = CONSOLE.read_text(encoding="utf-8")
        cls.launcher = LAUNCHER.read_text(encoding="utf-8")
        cls.config = CONFIG.read_text(encoding="utf-8")
        cls.audit_helper = AUDIT_HELPER.read_text(encoding="utf-8")
        cls.auth_override = AUTH_OVERRIDE.read_text(encoding="utf-8")
        cls.compose = COMPOSE.read_text(encoding="utf-8")

    def test_console_uses_protected_live_endpoints(self):
        self.assertIn("/api/auth/login", self.console)
        self.assertIn("/api/v1/security/ablation", self.console)
        self.assertIn("/api/v1/causal/extract", self.console)
        self.assertIn("/api/v1/causal/reviews", self.console)
        self.assertIn("/api/v1/memory/retrieve", self.console)
        self.assertNotIn("/api/mcp/tools/retrieve_context", self.console)
        self.assertIn("/api/v1/memory/ingest", self.console)
        self.assertIn("/api/sessions/${EVAL_SESSION}?dry_run=${dryRun}", self.console)
        self.assertNotIn("/mcp/tools/create_context", self.console)
        self.assertIn("live-${Date.now()}", self.console)
        self.assertIn("现场新增 Agent 记忆事件", self.console)

    def test_live_chain_uses_generic_retrieval_contract_and_never_marks_empty_results_complete(self):
        self.assertIn("body:JSON.stringify({ session_id:EVAL_SESSION, query:normalizedQuery, limit:5 })", self.console)
        handler = self.console.split("$('liveSeedRun').addEventListener", 1)[1].split("$('rrfRun').addEventListener", 1)[0]
        self.assertIn("const retrievalAudit = window.CompetitionAudit.normalizeRRFResponse(retrieval)", handler)
        self.assertIn("if (!retrievalAudit.auditComplete)", handler)
        self.assertIn("!retrievalAudit.evidencePresent || !retrievedText.trim()", handler)
        self.assertIn("setStage('retrieval', 'failed'", handler)
        self.assertIn("skipped_no_retrieval_evidence", handler)
        self.assertIn("typeof outputRedaction.redacted_content !== 'string'", handler)
        self.assertIn("setOutput('rrf', safeRetrieval)", handler)
        self.assertIn("main_chain_status:'completed_with_evidence'", handler)
        self.assertIn("data-stage=\"output\"]').classList.contains('active')", handler)
        self.assertIn("retrieval_contract_fusion_mode", self.console)

    def test_console_integrates_new_capabilities_only_through_protected_evidence_routes(self):
        """New research capabilities belong to the HTTP competition chain, not the legacy playground."""
        for path in (
            "/api/v1/evidence/episodes",
            "/api/v1/evidence/entities",
            "/api/v1/evidence/edges",
            "/api/v1/evidence/communities",
            "/api/v1/retrieval/risk-rerank",
            "/api/v1/lifecycle/status",
            "/api/v1/evidence/summary",
            "/api/v1/multimodal/image/deidentify",
            "/api/v1/multimodal/audio/privacy-analysis",
        ):
            self.assertIn(path, self.console)
        self.assertIn("candidate_origin:'owner_scoped_evidence'", self.console)
        self.assertIn("evaluated_evidence:true", self.console)
        self.assertIn("not_rrf_substitute", self.console)
        self.assertIn("riskInputFromLastEpisode", self.console)
        self.assertIn("[{ id:lastCapabilityEpisodeID }]", self.console)
        self.assertIn("owner-scoped", self.console)
        self.assertNotIn("riskInputsFromLastRRF", self.console)
        self.assertIn("original_returned !== false", self.console)
        self.assertIn("execution_mode !== 'memory_only'", self.console)
        self.assertNotIn("/api/tiered/", self.console)

    def test_new_capability_controls_are_disabled_in_offline_fixture_mode(self):
        self.assertIn("capabilityEpisodeRun", self.console)
        self.assertIn("capabilityCommunityRun", self.console)
        self.assertIn("capabilityRiskRun", self.console)
        self.assertIn("capabilityLifecycleRun", self.console)
        self.assertIn("capabilityMultimodalRun", self.console)
        self.assertIn("requireLiveCapability", self.console)

    def test_console_uses_one_validated_trace_across_lifecycle_calls(self):
        self.assertIn("let lifecycleTraceID = createTraceID();", self.console)
        self.assertIn("'X-Trace-ID':lifecycleTraceID", self.console)
        self.assertIn("function setStage(stage, state, message)", self.console)
        for stage in ("security", "causal", "storage", "retrieval", "deletion"):
            self.assertIn(f'data-stage="{stage}"', self.console)

    def test_live_main_chain_runs_causal_security_ingest_and_retrieval_in_order(self):
        handler = self.console.split("$('liveSeedRun').addEventListener", 1)[1].split("$('rrfRun').addEventListener", 1)[0]
        stages = [
            "setStage('security', 'active'",
            "const securityPreview = await ingestRequest(false)",
            "'/api/v1/causal/extract'",
            "const ingestion = await ingestRequest(true)",
            "runRRF(content)",
        ]
        positions = [handler.index(stage) for stage in stages]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("use_llm:false", handler)
        self.assertIn("有效 abstain", handler)
        self.assertIn("let causal;", handler)
        self.assertIn("impact:'因果分析失败不阻断安全写入与检索'", handler)
        self.assertIn("security_preview:securityPreview, causal, ingestion, retrieval", handler)
        self.assertIn("任务代理调用外部工具后返回权限异常，随后触发重试并生成待审核结果。", self.console)

    def test_live_token_is_shared_without_persisting_the_bridge_token(self):
        self.assertIn("sessionStorage.getItem('jwt_token')", self.console)
        self.assertIn("localStorage.getItem('jwt_token')", self.console)
        self.assertIn("token = event.data.token", self.console)
        self.assertNotIn("sessionStorage.setItem('jwt_token'", self.console)
        audit = (ROOT / "web" / "competition-audit.html").read_text(encoding="utf-8")
        multimodal = (ROOT / "web" / "multimodal_demo.html").read_text(encoding="utf-8")
        self.assertIn("sessionStorage.getItem('jwt_token')", audit)
        self.assertIn("sessionStorage.getItem('jwt_token')", multimodal)
        self.assertIn("localStorage.getItem('jwt_token')", audit)
        self.assertIn("localStorage.getItem('jwt_token')", multimodal)
        self.assertIn("sessionStorage.getItem('auth_token')", multimodal)
        self.assertNotIn("localStorage.setItem('jwt_token'", multimodal)
        self.assertIn("response.json()", multimodal)
        self.assertIn("result.deidentified_image", multimodal)
        self.assertIn("await image.decode()", multimodal)
        self.assertIn("/api/v1/multimodal/image/fixture-evaluation", multimodal)
        self.assertIn("synthetic_demo_only", multimodal)
        self.assertIn("estimateRegionCoverage(regions", multimodal)
        self.assertNotIn("response.blob()", multimodal)

    def test_model_unlearning_status_is_connected_without_claiming_success(self):
        self.assertIn("id=\"modelUnlearningStatusRun\"", self.console)
        self.assertIn("/api/v1/model-unlearning/status", self.console)
        self.assertIn("modelUnlearningStatusOutput", self.console)

    def test_security_ablation_is_server_owned_and_complete(self):
        self.assertIn('id="securityProfiles"', self.console)
        self.assertIn("['regex_only','asdf','asdf_casia','asdf_casia_pccm']", self.console)
        self.assertIn("sample_id:`synthetic_${Date.now()}`", self.console)
        self.assertIn("synthetic:true", self.console)
        self.assertIn("不代表达到正式指标", self.console)

    def test_causal_review_and_counterfactual_remain_governed(self):
        self.assertIn('id="reviewSubmit"', self.console)
        self.assertIn("training_applied", self.console)
        self.assertIn("未直接进入训练集", self.console)
        self.assertIn("synthetic:true", self.console)
        self.assertIn("mode:'research_preview'", self.console)
        self.assertIn("persisted:false", self.console)
        self.assertIn("clinical_advice:false", self.console)
        self.assertIn("不生成新的医学机制、诊断或治疗建议", self.console)

    def test_deletion_proof_runs_probes_and_idempotency_without_raw_text(self):
        self.assertIn("const beforeProbe = retrievalProbe(await runRRF(probeQuery))", self.console)
        self.assertIn("const afterProbe = retrievalProbe(await runRRF(probeQuery))", self.console)
        self.assertIn("const idempotent = deletionEvidence(await sessionDelete(false))", self.console)
        self.assertIn("evidence_sha256", self.console)
        self.assertIn("scope_sha256", self.console)
        self.assertIn("certificate_sha256", self.console)
        self.assertIn("不代表梯度或模型参数遗忘", self.console)
        certificate_builder = self.console.split("const certificate =", 1)[1].split("certificate.certificate_sha256", 1)[0]
        self.assertNotIn("causalText", certificate_builder)
        self.assertNotIn("liveRecord", certificate_builder)
        self.assertNotIn("content:", certificate_builder)

    def test_fixture_mode_has_no_network_or_mutating_controls(self):
        self.assertIn("严格离线：不联网、不写入、不检索、不删除", self.console)
        for control in ("securityRun", "researchRun", "liveSeedRun", "rrfRun", "unlearningVerify", "unlearningRun", "reviewSubmit"):
            self.assertIn(control, self.console)
        fixture_branch = self.console.split("async function refreshStatus()", 1)[1].split("function requireEvalScope", 1)[0]
        self.assertLess(fixture_branch.index("if (fixtureMode)"), fixture_branch.index("fetch(API_BASE + '/health'"))

    def test_console_research_agent_uses_protected_read_only_contract(self):
        self.assertIn('id="researchTopic"', self.console)
        self.assertIn('id="researchSourceUrl"', self.console)
        self.assertIn('id="researchRun"', self.console)
        self.assertIn("/api/v1/agent/execute", self.console)
        self.assertIn("authoritative_web_search", self.console)
        self.assertIn("authoritative_source_fetch", self.console)
        self.assertIn("source_evidence", self.console)
        self.assertIn("content_sha256", self.console)
        self.assertIn("retrieved_at", self.console)
        self.assertIn("Array.isArray(raw) ? raw[0] : raw", self.console)
        self.assertIn("write_applied", self.console)
        self.assertIn("不能模拟权威来源证据", self.console)

    def test_console_research_agent_fences_untrusted_sources_and_personal_data(self):
        self.assertIn("const allowed = ['who.int', 'nhc.gov.cn', 'chinacdc.cn', 'nmpa.gov.cn']", self.console)
        self.assertIn("parsed.protocol === 'https:'", self.console)
        self.assertIn("不要输入真实用户记忆、访问令牌、凭证或其他个人信息", self.console)
        self.assertIn("不得编造", self.console)
        self.assertIn("不得写入、归档、通知、删除或修改任何记录", self.console)

    def test_console_defaults_to_analysis_and_fences_destructive_scope(self):
        self.assertIn('id="persist" type="checkbox"', self.console)
        self.assertIn("persist && $('persistPhrase').value.trim() !== 'PERSIST'", self.console)
        self.assertIn("const EVAL_USER = 'eval_user_001'", self.console)
        self.assertIn("const EVAL_SESSION = 'eval_retrieval_test'", self.console)
        self.assertIn("DELETE ${EVAL_SESSION}", self.console)
        self.assertIn("sessionDelete(true)", self.console)
        self.assertIn("sessionDelete(false)", self.console)
        self.assertIn("$('deletePhrase').value.trim() !== `DELETE ${EVAL_SESSION}`", self.console)

    def test_console_reports_request_errors_as_failed_actions(self):
        self.assertIn("请求失败：${now()}", self.console)
        self.assertIn("请求未执行", self.console)

    def test_console_does_not_persist_password_or_token(self):
        self.assertNotRegex(self.console, r"(?:localStorage|sessionStorage)\s*\.\s*setItem\s*\(\s*['\"](?:jwt_token|auth_token|token)")
        self.assertIn("let token = readPortalToken();", self.console)
        self.assertIn("$('password').value = '';", self.console)
        self.assertIn("offline_fixture", self.console)
        self.assertIn("不能模拟 RRF 证据", self.console)
        self.assertIn("model_tier:'fixture_only'", self.console)
        self.assertIn("quality:{tuple_valid:true", self.console)
        self.assertIn("evidence_spans", self.console)
        self.assertIn('autocomplete="off"', self.console)

    def test_console_accepts_only_in_memory_portal_auth_bridge(self):
        self.assertIn("contextkeeper-auth-ready", self.console)
        self.assertIn("contextkeeper-auth", self.console)
        self.assertIn("contextkeeper-auth-revoked", self.console)
        self.assertIn("event.origin !== location.origin", self.console)
        self.assertIn("event.source !== window.opener", self.console)
        self.assertIn("window.opener.postMessage", self.console)
        self.assertIn("announceAuthReady();", self.console)
        self.assertNotRegex(self.console, r"[?&](?:token|jwt)=")

    def test_launcher_records_safe_manifest_and_checks_mode(self):
        self.assertIn('[ValidateSet("ollama", "fixture")]', self.launcher)
        self.assertIn("/api/auth/login", self.launcher)
        self.assertIn("/api/tags", self.launcher)
        self.assertIn('credential_source = "environment"', self.launcher)
        self.assertIn("token_persisted = $false", self.launcher)
        self.assertIn("run_manifest.json", self.launcher)
        self.assertIn("$consoleMode = if ($isFixture) { \"fixture\" } else { \"live\" }", self.launcher)
        self.assertIn("competition_console.html?mode=$consoleMode", self.launcher)
        self.assertIn("requested_mode = $Mode", self.launcher)
        self.assertIn("console_mode = $consoleMode", self.launcher)
        manifest = self.launcher.split("$manifest =", 1)[1].split("$manifest |", 1)[0]
        self.assertNotIn("EVAL_PASSWORD", manifest)
        self.assertNotIn("token =", manifest)

    def test_launcher_fixture_mode_is_truly_offline(self):
        """The offline fallback must not require a service or protected credentials."""
        self.assertIn('$isFixture = $Mode -eq "fixture"', self.launcher)
        self.assertIn("Offline fixture mode: no service, credentials, model, or evaluation API required", self.launcher)
        self.assertIn('if ($isFixture) {', self.launcher)
        self.assertIn('if (-not $isFixture) {', self.launcher)
        self.assertIn('if ($RunIsolatedUnlearning -and $isFixture)', self.launcher)
        self.assertIn('artifacts = $(if ($isFixture) { ,@("run_manifest.json", "smoke.json") }', self.launcher)
        self.assertIn('--mode fixture --json-output (Join-Path $RunDir "smoke.json")', self.launcher)
        self.assertIn('$([System.Uri]::new($consolePath).AbsoluteUri)?mode=$consoleMode', self.launcher)
        # The credential guard is inside the live-mode branch, not at script scope.
        credential_guard = 'if (-not $env:EVAL_USER_ID -or -not $env:EVAL_PASSWORD)'
        self.assertEqual(self.launcher.count(credential_guard), 1)
        self.assertLess(self.launcher.index(credential_guard), self.launcher.index('\n}\n\n$manifest'))

    def test_embedded_javascript_has_valid_syntax_when_node_is_available(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        pages = {
            "competition_console.html": self.console,
            "competition-audit.html": (ROOT / "web" / "competition-audit.html").read_text(encoding="utf-8"),
            "multimodal_demo.html": (ROOT / "web" / "multimodal_demo.html").read_text(encoding="utf-8"),
        }
        for page_name, page in pages.items():
            inline_scripts = [body for attrs, body in re.findall(r"<script((?:\s[^>]*)?)>(.*?)</script>", page, re.DOTALL) if "src=" not in attrs]
            self.assertTrue(inline_scripts, f"{page_name} has no inline script to validate")
            for index, script_body in enumerate(inline_scripts):
                with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as handle:
                    handle.write(script_body)
                    script_path = handle.name
                try:
                    completed = subprocess.run([node, "--check", script_path], capture_output=True, text=True, check=False)
                    self.assertEqual(completed.returncode, 0, f"{page_name} inline script {index}: {completed.stderr}")
                finally:
                    Path(script_path).unlink(missing_ok=True)

    def test_console_exposes_causal_audit_actions(self):
        self.assertIn('id="causalQuality"', self.console)
        self.assertIn('id="causalEvidence"', self.console)
        self.assertIn('id="causalRerun"', self.console)
        self.assertIn('id="causalCopy"', self.console)
        self.assertIn("evidence_spans", self.console)
        self.assertIn("model_tier", self.console)

    def test_console_exposes_structured_rrf_source_audit(self):
        self.assertIn('id="rrfAuditStatus"', self.console)
        self.assertIn('id="rrfSources"', self.console)
        self.assertIn('id="rrfResults"', self.console)
        self.assertIn('js/competition-audit.js', self.console)
        self.assertIn("多来源融合完成", self.console)
        self.assertIn("BM25 词法检索", self.console)
        self.assertIn("图谱 2-hop", self.console)
        self.assertIn("来源审计不完整", self.console)
        self.assertIn("本次响应没有可追溯的检索结果", self.console)

    def test_console_groups_competition_actions_into_responsive_audit_sections(self):
        self.assertIn("能力面板", self.console)
        self.assertIn("grid-template-columns:repeat(12, minmax(0, 1fr))", self.console)
        self.assertIn("@media (max-width:980px)", self.console)
        self.assertIn('aria-label="记忆子图验证"', self.console)
        self.assertIn('aria-label="多模态最小化处理验证"', self.console)

    def test_rrf_audit_normalizer_uses_only_response_evidence(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = r'''
const audit = require(process.argv[1]);
const normalized = audit.normalizeRRFResponse({data:{
  retrieval_metadata:{
    retrieval_fusion_mode:'rrf_2_sources',
    retrieval_active_sources:['vector','timeline'],
    retrieval_empty_sources:['knowledge'],
    source_statuses:{vector:'success',knowledge:'timeout',timeline:'success'},
    source_latency_ms:{vector:17,knowledge:500,timeline:24},
    source_candidate_counts:{vector:3,knowledge:0,timeline:2},
    wall_clock_latency_ms:503
  },
  contexts:[{doc_id:'doc-7',content:'真实返回记录',metadata:{
    rrf_score:0.031,
    rrf_sources:['timeline','vector'],
    rrf_ranks:{vector:1,timeline:2}
  }}]
}});
if (normalized.fusionMode !== 'rrf_2_sources') process.exit(10);
if (!normalized.auditComplete || !normalized.evidencePresent) process.exit(11);
if (normalized.sources[1].status !== 'timeout' || normalized.sources[1].candidateCount !== 0) process.exit(12);
if (normalized.results[0].docId !== 'doc-7' || normalized.results[0].score !== 0.031) process.exit(13);
if (normalized.sources.find(source => source.name === 'bm25').status !== 'skipped') process.exit(15);
if (normalized.sources.find(source => source.name === 'graph_2hop').status !== 'skipped') process.exit(16);
const missing = audit.normalizeRRFResponse({contexts:[]});
if (missing.auditComplete || missing.evidencePresent || missing.fusionMode !== 'unknown') process.exit(14);
const generic = audit.normalizeRRFResponse({trace_id:'trace-generic',retrieval_metadata:{
  retrieval_contract_fusion_mode:'rrf_2_sources',
  retrieval_contract_source_statuses:{vector:'success',bm25:'success',graph_2hop:'compatibility_only'},
  retrieval_contract_source_latency_ms:{vector:12,bm25:4,graph_2hop:null},
  retrieval_contract_source_candidate_counts:{vector:2,bm25:1,graph_2hop:0},
  wall_clock_latency_ms:18
},contexts:[{doc_id:'doc-generic',content:'server-redacted',metadata:{rrf_score:0.04,rrf_sources:['vector','bm25'],rrf_ranks:{vector:1,bm25:1}}}]});
if (generic.fusionMode !== 'rrf_2_sources' || !generic.auditComplete || !generic.evidencePresent) process.exit(20);
if (generic.sources.map(source => source.name).join(',') !== 'vector,bm25,graph_2hop') process.exit(21);
if (generic.sources[2].status !== 'compatibility_only' || generic.results[0].docId !== 'doc-generic') process.exit(22);
if (generic.sources[1].latencyMs !== 4 || generic.sources[1].candidateCount !== 1) process.exit(24);
const genericEmpty = audit.normalizeRRFResponse({retrieval_metadata:{
  retrieval_contract_fusion_mode:'no_evidence',
  retrieval_contract_source_statuses:{vector:'empty',bm25:'empty',graph_2hop:'compatibility_only'},
  retrieval_contract_source_latency_ms:{vector:8,bm25:2,graph_2hop:0},
  retrieval_contract_source_candidate_counts:{vector:0,bm25:0,graph_2hop:0},
  wall_clock_latency_ms:10
},contexts:[]});
if (!genericEmpty.auditComplete || genericEmpty.evidencePresent || genericEmpty.fusionMode !== 'no_evidence') process.exit(23);
const incompleteTiming = audit.normalizeRRFResponse({retrieval_metadata:{
  retrieval_contract_fusion_mode:'rrf_2_sources',
  retrieval_contract_source_statuses:{vector:'success',bm25:'success',graph_2hop:'compatibility_only'},
  wall_clock_latency_ms:18
},contexts:[{doc_id:'doc-no-timing',content:'x'}]});
if (incompleteTiming.auditComplete) process.exit(25);
'''
        completed = subprocess.run(
            [node, "-e", script, str(AUDIT_HELPER)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_local_api_override_and_connection_error_are_actionable(self):
        self.assertIn("new URLSearchParams(window.location.search).get('api')", self.config)
        self.assertIn("?api=http://127.0.0.1:8088", self.auth_override)
        self.assertIn("Failed to fetch", self.auth_override)
        self.assertIn("请确认 Docker/服务已启动", self.auth_override)

    def test_compose_allows_common_local_static_server_origins(self):
        self.assertIn("http://localhost:5500", self.compose)
        self.assertIn("http://127.0.0.1:5500", self.compose)
        self.assertIn("http://localhost:5173", self.compose)


if __name__ == "__main__":
    unittest.main()
