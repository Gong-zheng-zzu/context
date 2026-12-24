'use strict';

// Live driver exercising the compiled extension MCP client (default axios HTTP path)
// against a real Go server. Invoked in two phases by ide_plugin_mcp_e2e.py so Web review
// happens between draft submission and post-approval query. Config arrives via env only.

const {
  ProjectMemoryMcpClient,
  ProjectMemoryMcpError,
  formatExperienceMarkdown,
} = require('../out/projectMemoryMcp');

function client(baseUrl, jwt) {
  return new ProjectMemoryMcpClient({
    baseUrl,
    tokenProvider: () => Promise.resolve(jwt),
    timeoutMs: 15000,
  });
}

async function runPhase1(cfg) {
  const author = client(cfg.baseUrl, cfg.authorJwt);
  const peer = client(cfg.baseUrl, cfg.peerJwt);
  const out = {};

  try {
    await author.callTool('approve_project_experience', { proposal_id: 'x' });
    out.tool_allowlist_blocked = false;
  } catch (e) {
    out.tool_allowlist_blocked = e instanceof ProjectMemoryMcpError && e.kind === 'tool_not_allowed';
  }

  try {
    await author.callTool('query_project_experience', { query: 'DEV-42', user_id: cfg.nonMemberUser });
    out.identity_spoof_blocked = false;
  } catch (e) {
    out.identity_spoof_blocked = e instanceof ProjectMemoryMcpError && e.kind === 'identity_spoof_blocked';
  }

  try {
    await client(cfg.baseUrl, undefined).queryExperience('DEV-42');
    out.auth_missing_blocked = false;
  } catch (e) {
    out.auth_missing_blocked = e instanceof ProjectMemoryMcpError && e.kind === 'auth_missing';
  }

  const pre = await peer.queryExperience(cfg.query, 10);
  out.pre_approval_count = pre.count;
  out.pre_approval_transport = pre.transport;

  const draft = await author.submitDraft({
    sourceSessionId: cfg.sourceSessionId,
    sourceDocId: cfg.sourceDocId,
    title: cfg.title,
    summary: cfg.summary,
  });
  out.draft_submitted = draft.success === true;
  out.draft_state = draft.proposal && draft.proposal.state;
  out.draft_publication_status = draft.publication_status;
  out.proposal_id = draft.proposal && (draft.proposal.proposal_id || draft.proposal.id);
  out.draft_version = draft.proposal && draft.proposal.version;

  const pending = await peer.queryExperience(cfg.query, 10);
  out.pending_approval_count = pending.count;
  return out;
}

async function runPhase2(cfg) {
  const peer = client(cfg.baseUrl, cfg.peerJwt);
  const nonmember = client(cfg.baseUrl, cfg.nonMemberJwt);
  const out = {};

  const post = await peer.queryExperience(cfg.query, 10);
  out.post_approval_count = post.count;
  out.retrieval_path = post.retrieval_path;
  out.transport = post.transport;
  const results = Array.isArray(post.results) ? post.results : [];
  out.summary_contains_fix = results.some(r => String(r.summary || '').includes('/api/v1/auth/token'));
  out.canary_leaked = JSON.stringify(post).includes(cfg.privateCanary);
  const md = formatExperienceMarkdown(post);
  out.markdown_has_title = md.includes(cfg.title);
  out.markdown_no_private_canary = !md.includes(cfg.privateCanary);

  try {
    await nonmember.queryExperience(cfg.query, 10);
    out.nonmember_status = 0;
  } catch (e) {
    out.nonmember_status = e.status || -1;
    out.nonmember_error_kind = e.kind;
  }
  try {
    await nonmember.queryExperience(cfg.query, 10);
  } catch (e) {
    out.nonmember_token_leaked = String(e.message).includes(cfg.nonMemberJwt);
  }

  try {
    await peer.queryExperience(cfg.query, 10, 'ws-other-workspace');
    out.workspace_override_status = 0;
  } catch (e) {
    out.workspace_override_status = e.status || -1;
  }
  return out;
}

(async () => {
  const cfg = JSON.parse(process.env.IDE_E2E_CONFIG || '{}');
  const phase = process.argv[2];
  const result = phase === 'phase1' ? await runPhase1(cfg) : await runPhase2(cfg);
  process.stdout.write(JSON.stringify(result));
})().catch(err => {
  process.stderr.write(String(err && err.stack || err));
  process.exit(1);
});
