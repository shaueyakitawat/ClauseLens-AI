// Reproducible unit tests for pure deterministic Contract Intelligence metrics.
// Run with: node src/components/intelligence/intelligenceMetrics.test.mjs (from frontend/)
// Uses esbuild already bundled by Vite — zero extra dependencies required.

import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, '../../..');
const require = createRequire(import.meta.url);
const esbuild = require(path.join(frontendDir, 'node_modules/esbuild'));

const out = esbuild.buildSync({
  entryPoints: [path.join(__dirname, 'intelligenceMetrics.ts')],
  bundle: true,
  format: 'cjs',
  platform: 'node',
  write: false,
});

const mod = { exports: {} };
new Function('require', 'module', 'exports', out.outputFiles[0].text)(
  require,
  mod,
  mod.exports,
);
const api = mod.exports;

// 1. Zero denominators must display N/A, never fabricated percentages.
const emptyReview = {
  review_id: 'r0',
  document_id: 'd0',
  document_version: 1,
  playbook_version: '1.0',
  status: 'PARTIAL',
  contract_metadata: {},
  clauses: [],
  findings: [],
  proposed_edits: [],
  edit_conflicts: [],
  decision_audit_log: [],
  constraint_reconciliation: [],
  execution_trace: [],
  rule_coverage: [],
  policy_coverage: {
    total_active_rules: 2,
    evaluated_rules: [],
    partially_evaluated_rules: [],
    unevaluated_rules: [],
    potentially_missing_clauses: [],
    not_applicable_rules: ['R1', 'R2'],
    unresolved_constraints: [],
    items: [],
  },
  summary: { total_active_rules: 2, fully_evaluated_rules: 0 },
  processing_errors: [],
  created_at: '',
};
const sc0 = api.computeTrustScorecard(emptyReview);
assert.equal(sc0.policyCoverage.displayValue, 'N/A');
assert.equal(sc0.policyCoverage.percentage, null);
assert.equal(sc0.evidenceVerification.displayValue, 'N/A');
assert.equal(sc0.redlineVerification.displayValue, 'N/A');
assert.equal(sc0.isPartial, true);

// 2. Accepted amendment is NOT auto-counted as resolved; missing/unlocated grouped separately.
const review = {
  ...emptyReview,
  status: 'COMPLETED',
  clauses: [
    {
      id: 'C1',
      section_number: '1',
      title: 'Term',
      original_text: 'x',
      start_offset: 0,
      end_offset: 1,
      document_id: 'd0',
    },
  ],
  policy_coverage: {
    total_active_rules: 4,
    evaluated_rules: ['R1', 'R2', 'R3'],
    partially_evaluated_rules: ['R4'],
    unevaluated_rules: [],
    potentially_missing_clauses: ['R2'],
    not_applicable_rules: [],
    unresolved_constraints: [],
    items: [],
  },
  findings: [
    {
      id: 'F1',
      clause_id: 'C1',
      section_number: '1',
      rule_id: 'R1',
      category: 'Payment',
      title: 'Net 15',
      finding_status: 'DEVIATION',
      severity: 'HIGH',
      decision_category: 'MANDATORY_ESCALATION',
      mandatory_escalation: true,
      evidence_verified: true,
      suggested_replacement: 'Net 30',
      replacement_validation_status: 'VERIFIED',
      human_decision: 'ACCEPTED',
      post_edit_resolved: false,
      is_advisory: false,
      unresolved_questions: [],
    },
    {
      id: 'F2',
      clause_id: null,
      section_number: null,
      rule_id: 'R2',
      category: 'Auto-Renewal',
      title: 'Missing penalty-free term',
      finding_status: 'MISSING_CLAUSE',
      severity: 'HIGH',
      decision_category: 'HUMAN_REVIEW',
      mandatory_escalation: false,
      evidence_verified: null,
      source_quote: null,
      suggested_replacement: null,
      replacement_validation_status: 'NOT_AVAILABLE',
      human_decision: 'PENDING',
      post_edit_resolved: false,
      is_advisory: false,
      unresolved_questions: ['Confirm penalty-free wording?'],
    },
    {
      id: 'F3',
      clause_id: 'C1',
      section_number: '1',
      rule_id: 'R3',
      category: 'Data',
      title: 'Vendor owns data',
      finding_status: 'DEVIATION',
      severity: 'CRITICAL',
      decision_category: 'HUMAN_REVIEW',
      mandatory_escalation: false,
      evidence_verified: true,
      suggested_replacement: 'Customer owns data',
      replacement_validation_status: 'REQUIRES_REVIEW',
      human_decision: 'REJECTED',
      post_edit_resolved: false,
      is_advisory: false,
      redline_validation: { newly_introduced_terms: ['irrevocable'], remaining_issues: [] },
      unresolved_questions: [],
    },
    {
      id: 'F4',
      clause_id: 'C1',
      section_number: '1',
      rule_id: null,
      category: 'Risk',
      title: 'Exclusion',
      finding_status: 'OUTSIDE_PLAYBOOK',
      severity: 'MEDIUM',
      decision_category: 'HUMAN_REVIEW',
      mandatory_escalation: false,
      evidence_verified: false,
      suggested_replacement: null,
      replacement_validation_status: 'NOT_AVAILABLE',
      human_decision: 'PENDING',
      post_edit_resolved: false,
      is_advisory: true,
      unresolved_questions: [],
    },
  ],
};

const sc = api.computeTrustScorecard(review);
assert.equal(sc.policyCoverage.displayValue, '3/4');
assert.equal(sc.policyCoverage.incompleteCount, 1);
assert.equal(sc.evidenceVerification.displayValue, '2/3'); // F2 missing clause excluded
assert.equal(sc.evidenceVerification.missingClauseCount, 1);
assert.equal(sc.redlineVerification.displayValue, '1/2'); // F1 verified, F3 requires review
assert.equal(sc.redlineVerification.requiresReviewCount, 1);
assert.equal(sc.humanIntervention.totalUnresolved, 2); // F2 + F4 (F1 accepted, F3 rejected)

const impact = api.computeReviewImpact(review, null);
assert.equal(impact.originalDeviations, 3);
assert.equal(impact.acceptedAmendments, 1);
assert.equal(impact.validatedResolutions, 0);
assert.equal(impact.outstandingDeviations, 3);
assert.equal(impact.rejectedSuggestions, 1);
assert.match(impact.statement, /1 amendment accepted\. 0 independently verified resolutions\./);

const gAll = api.buildRiskGraph(review, 'all');
assert.equal(gAll.unlocatedCount, 1);
assert.ok(gAll.sections.some((s) => s.id === 'UNLOCATED' && s.label === 'Unlocated / missing provision'));
assert.equal(api.buildRiskGraph(review, 'accepted').findings.length, 1);
assert.equal(api.buildRiskGraph(review, 'advisory').findings.length, 1);
assert.equal(api.buildRiskGraph(review, 'critical_high').findings.length, 3);

const insights = api.computeAmendmentInsights(review, null);
assert.equal(insights.newlyIntroducedTerms.length, 1);
assert.deepEqual(insights.newlyIntroducedTerms[0].terms, ['irrevocable']);
assert.equal(insights.unverifiedReplacements.length, 1);
assert.equal(insights.unresolvedQuestions.length, 1);

const prio = api.computeReviewPriorities(review.findings, 3);
assert.equal(prio.length, 1);
assert.equal(prio[0].findingId, 'F2');

console.log('intelligenceMetrics.test.mjs: all assertions passed');
