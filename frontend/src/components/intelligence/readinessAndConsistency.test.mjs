// Reproducible regression tests for Contract Readiness Assessment & Cross-Clause Consistency.
// Run with: node src/components/intelligence/readinessAndConsistency.test.mjs (from frontend/)

import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, '../../..');
const require = createRequire(import.meta.url);
const esbuild = require(path.join(frontendDir, 'node_modules/esbuild'));

function loadTs(file) {
  const out = esbuild.buildSync({
    entryPoints: [path.join(__dirname, file)],
    bundle: true,
    format: 'cjs',
    platform: 'node',
    write: false,
  });
  const mod = { exports: {} };
  new Function('require', 'module', 'exports', out.outputFiles[0].text)(require, mod, mod.exports);
  return mod.exports;
}

const { assessContractReadiness } = loadTs('readinessAssessment.ts');
const { detectCrossClauseConflicts } = loadTs('crossClauseConsistency.ts');

const baseReview = (overrides = {}) => ({
  review_id: 'rev-test',
  document_id: 'doc-test',
  document_version: 1,
  playbook_version: '1.1.0',
  status: 'COMPLETED',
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
    evaluated_rules: ['R002', 'R006'],
    partially_evaluated_rules: [],
    unevaluated_rules: [],
    potentially_missing_clauses: [],
    not_applicable_rules: [],
    unresolved_constraints: [],
    items: [],
  },
  summary: { total_active_rules: 2, fully_evaluated_rules: 2 },
  processing_errors: [],
  created_at: '',
  ...overrides,
});

// 4. Unresolved mandatory escalation blocks readiness (even when escalated!)
{
  const r = baseReview({
    findings: [
      {
        id: 'F1', rule_id: 'R006', category: 'Payment Terms', title: 'Net 15',
        finding_status: 'DEVIATION', severity: 'HIGH', decision_category: 'MANDATORY_ESCALATION',
        mandatory_escalation: true, escalation_source: 'PLAYBOOK_POLICY',
        human_decision: 'ESCALATED', post_edit_resolved: false, is_advisory: false, unresolved_questions: [],
      },
    ],
  });
  const res = assessContractReadiness(r);
  assert.equal(res.state, 'ESCALATION_REQUIRED');
  assert.equal(res.totalBlockers, 1);
  assert.equal(res.topBlockers[0].routingFunction, 'Finance');
}

// 5. Accepted-but-unverified amendment blocks readiness
{
  const r = baseReview({
    findings: [
      {
        id: 'F1', rule_id: 'R002', category: 'Termination for Convenience', title: '7 days notice',
        finding_status: 'DEVIATION', severity: 'MEDIUM', decision_category: 'AUTO_SUGGEST',
        mandatory_escalation: false, human_decision: 'ACCEPTED', post_edit_resolved: false,
        is_advisory: false, unresolved_questions: [],
      },
    ],
  });
  const res = assessContractReadiness(r);
  assert.equal(res.state, 'HUMAN_REVIEW_REQUIRED');
  assert.match(res.topBlockers[0].reason, /not been independently verified/i);
}

// 6. Partial analysis blocks readiness
{
  const r = baseReview({
    status: 'PARTIAL',
    policy_coverage: {
      total_active_rules: 2, evaluated_rules: ['R002'],
      partially_evaluated_rules: ['R006'], unevaluated_rules: [],
      potentially_missing_clauses: [], not_applicable_rules: [],
      unresolved_constraints: [], items: [],
    },
  });
  const res = assessContractReadiness(r);
  assert.equal(res.state, 'ANALYSIS_INCOMPLETE');
}

// 7. Rejected suggestion does NOT remove underlying deviation
{
  const r = baseReview({
    findings: [
      {
        id: 'F1', rule_id: 'R002', category: 'Termination for Convenience', title: '7 days notice',
        finding_status: 'DEVIATION', severity: 'MEDIUM', decision_category: 'AUTO_SUGGEST',
        mandatory_escalation: false, human_decision: 'REJECTED', post_edit_resolved: false,
        is_advisory: false, unresolved_questions: [],
      },
    ],
  });
  const res = assessContractReadiness(r);
  assert.equal(res.state, 'HUMAN_REVIEW_REQUIRED');
  assert.equal(res.totalBlockers, 1);
  assert.match(res.topBlockers[0].reason, /rejected/i);
}

// 8. Verified resolutions + advisory-only observation -> READY_FOR_APPROVAL_REVIEW
{
  const r = baseReview({
    findings: [
      {
        id: 'F1', rule_id: 'R002', category: 'Termination', title: '7 days notice',
        finding_status: 'DEVIATION', severity: 'MEDIUM', decision_category: 'AUTO_SUGGEST',
        mandatory_escalation: false, human_decision: 'ACCEPTED', post_edit_resolved: true,
        is_advisory: false, unresolved_questions: [],
      },
      {
        id: 'F2', rule_id: null, category: 'Risk', title: 'Advisory note',
        finding_status: 'OUTSIDE_PLAYBOOK', severity: 'LOW', decision_category: 'HUMAN_REVIEW',
        mandatory_escalation: false, human_decision: 'PENDING', post_edit_resolved: false,
        is_advisory: true, unresolved_questions: [],
      },
    ],
  });
  const res = assessContractReadiness(r);
  assert.equal(res.state, 'READY_FOR_APPROVAL_REVIEW');
  assert.equal(res.totalBlockers, 0);
  assert.equal(res.advisoryCount, 1);
}

// 9. Conflicting comparable notice periods across distinct verified sections
{
  const r = baseReview({
    extraction: {
      document_id: 'd1', title: 'MSA',
      clauses: [
        {
          clause_id: 'C1', section_number: '1', heading: 'Term', category: 'Term', original_text: '',
          obligations: [{
            obligation_id: 'O1', clause_id: 'C1', category: 'Auto-Renewal',
            obligation_type: 'NON_RENEWAL_NOTICE_PERIOD', subject_party: 'either party',
            action: 'Give notice', value: 15, unit: 'days', source_quote: '15 days notice of non-renewal',
            evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
        {
          clause_id: 'C8', section_number: '8', heading: 'Renewal Schedule', category: 'Term', original_text: '',
          obligations: [{
            obligation_id: 'O2', clause_id: 'C8', category: 'Auto-Renewal',
            obligation_type: 'NON_RENEWAL_NOTICE_PERIOD', subject_party: 'either party',
            action: 'Give notice', value: 45, unit: 'days', source_quote: '45 days prior notice of non-renewal',
            evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
      ],
    },
  });
  const out = detectCrossClauseConflicts(r);
  assert.equal(out.conflicts.length, 1);
  assert.equal(out.conflicts[0].firstSection, 'Section 1');
  assert.equal(out.conflicts[0].secondSection, 'Section 8');
}

// 10. Different obligations sharing identical units ('days') -> NO conflict
{
  const r = baseReview({
    extraction: {
      document_id: 'd2', title: 'MSA',
      clauses: [
        {
          clause_id: 'C1', section_number: '1', heading: 'Term', category: 'Term', original_text: '',
          obligations: [
            {
              obligation_id: 'O1', clause_id: 'C1', category: 'Term',
              obligation_type: 'INITIAL_CONTRACT_TERM', action: 'Duration',
              value: 30, unit: 'days', source_quote: 'initial term of 30 days',
              evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
            },
            {
              obligation_id: 'O2', clause_id: 'C2', category: 'Auto-Renewal',
              obligation_type: 'NON_RENEWAL_NOTICE_PERIOD', action: 'Notice',
              value: 60, unit: 'days', source_quote: '60 days notice',
              evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
            },
          ],
        },
      ],
    },
  });
  assert.equal(detectCrossClauseConflicts(r).conflicts.length, 0);
}

// 11. Different conditional triggers -> NO conflict
{
  const r = baseReview({
    extraction: {
      document_id: 'd3', title: 'MSA',
      clauses: [
        {
          clause_id: 'C1', section_number: '1', heading: 'Term', category: 'Term', original_text: '',
          obligations: [{
            obligation_id: 'O1', clause_id: 'C1', category: 'Termination',
            obligation_type: 'TERMINATION_FOR_CONVENIENCE_NOTICE', condition: 'During pilot period',
            action: 'Terminate', value: 7, unit: 'days', source_quote: '7 days during pilot',
            evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
        {
          clause_id: 'C2', section_number: '2', heading: 'Post-Pilot', category: 'Term', original_text: '',
          obligations: [{
            obligation_id: 'O2', clause_id: 'C2', category: 'Termination',
            obligation_type: 'TERMINATION_FOR_CONVENIENCE_NOTICE', condition: 'After pilot period',
            action: 'Terminate', value: 30, unit: 'days', source_quote: '30 days after pilot',
            evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
      ],
    },
  });
  assert.equal(detectCrossClauseConflicts(r).conflicts.length, 0);
}

// 12. Distinct parties/scopes on liability -> NO conflict; opposing DATA_OWNERSHIP -> conflict
{
  const rDiffLiab = baseReview({
    extraction: {
      document_id: 'd4', title: 'MSA',
      clauses: [
        {
          clause_id: 'C1', section_number: '1', heading: 'Liability', category: 'Liability', original_text: '',
          obligations: [
            {
              obligation_id: 'O1', clause_id: 'C1', category: 'Liability',
              obligation_type: 'LIABILITY_CAP_FEE_PERIOD', subject_party: 'Vendor',
              action: 'Cap', value: 3, unit: 'months', source_quote: 'Vendor cap 3 months',
              evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
            },
            {
              obligation_id: 'O2', clause_id: 'C2', category: 'Liability',
              obligation_type: 'LIABILITY_CAP_FEE_PERIOD', subject_party: 'Customer',
              action: 'Cap', value: 12, unit: 'months', source_quote: 'Customer cap 12 months',
              evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
            },
          ],
        },
      ],
    },
  });
  assert.equal(detectCrossClauseConflicts(rDiffLiab).conflicts.length, 0);

  const rOppData = baseReview({
    extraction: {
      document_id: 'd5', title: 'MSA',
      clauses: [
        {
          clause_id: 'C5', section_number: '5', heading: 'Data', category: 'Data', original_text: '',
          obligations: [{
            obligation_id: 'O1', clause_id: 'C5', category: 'Data Ownership',
            obligation_type: 'DATA_OWNERSHIP', subject_party: 'Vendor',
            action: 'Owns data', source_quote: 'Vendor owns all data',
            evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
        {
          clause_id: 'C9', section_number: '9', heading: 'Addendum', category: 'Data', original_text: '',
          obligations: [{
            obligation_id: 'O2', clause_id: 'C9', category: 'Data Ownership',
            obligation_type: 'DATA_OWNERSHIP', subject_party: 'Customer',
            action: 'Owns data', source_quote: 'Customer owns all data',
            evidence_verified: true, exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
      ],
    },
  });
  assert.equal(detectCrossClauseConflicts(rOppData).conflicts.length, 1);
  assert.equal(detectCrossClauseConflicts(rOppData).conflicts[0].obligationType, 'DATA_OWNERSHIP');
}

// 13. No fabricated contradiction without verified evidence
{
  const rUnverified = baseReview({
    extraction: {
      document_id: 'd6', title: 'MSA',
      clauses: [
        {
          clause_id: 'C1', section_number: '1', heading: 'Pay', category: 'Payment', original_text: '',
          obligations: [{
            obligation_id: 'O1', clause_id: 'C1', category: 'Payment',
            obligation_type: 'PAYMENT_DUE_PERIOD', value: 15, unit: 'days',
            source_quote: '15 days', evidence_verified: false,
            exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
        {
          clause_id: 'C2', section_number: '2', heading: 'Pay2', category: 'Payment', original_text: '',
          obligations: [{
            obligation_id: 'O2', clause_id: 'C2', category: 'Payment',
            obligation_type: 'PAYMENT_DUE_PERIOD', value: 45, unit: 'days',
            source_quote: '45 days', evidence_verified: true,
            exceptions: [], ambiguity_notes: [], numeric_conflict: false,
          }],
        },
      ],
    },
  });
  assert.equal(detectCrossClauseConflicts(rUnverified).conflicts.length, 0);
}

console.log('readinessAndConsistency.test.mjs: all assertions passed');
