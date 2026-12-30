/**
 * Deterministic, explainable Contract Readiness Assessment.
 *
 * Answers: "What is currently preventing this contract from moving forward
 * to internal approval review?"
 *
 * Rules:
 * - Accepted suggestion does NOT automatically resolve a finding.
 * - Rejected suggestion does NOT resolve an underlying contractual deviation.
 * - Escalating a finding does NOT mean the issue is resolved.
 * - Incomplete analysis always prevents READY_FOR_APPROVAL_REVIEW.
 * - Escalation overrides are disclosed as unauthenticated prototype actions.
 * - Advisory-only observations do NOT block binding policy readiness.
 * - Never infers general legal safety.
 */

import type { Finding, ReviewPreviewResponse, ReviewResult } from '@/types/api';
import { formatSectionLabel, resolveDecisionBucket } from './intelligenceMetrics';

export type ReadinessState =
  | 'ANALYSIS_INCOMPLETE'
  | 'ESCALATION_REQUIRED'
  | 'CLARIFICATION_REQUIRED'
  | 'HUMAN_REVIEW_REQUIRED'
  | 'READY_FOR_APPROVAL_REVIEW';

export type RoutingFunction =
  | 'Finance'
  | 'Legal'
  | 'Procurement'
  | 'Data Governance'
  | 'Policy Owner';

export interface ReadinessBlocker {
  id: string;
  findingId: string | null;
  title: string;
  sectionLabel: string;
  ruleId: string | null;
  state: Exclude<ReadinessState, 'READY_FOR_APPROVAL_REVIEW'>;
  reason: string;
  routingFunction: RoutingFunction;
  overrideDisclosure?: string;
}

export interface ReadinessAssessment {
  state: ReadinessState;
  label: string;
  explanation: string;
  totalBlockers: number;
  topBlockers: ReadinessBlocker[];
  remainingBlockers: ReadinessBlocker[];
  advisoryCount: number;
  hasEscalationOverride: boolean;
}

export const READINESS_LABELS: Record<ReadinessState, string> = {
  ANALYSIS_INCOMPLETE: 'Analysis incomplete',
  ESCALATION_REQUIRED: 'Escalation required',
  CLARIFICATION_REQUIRED: 'Clarification required',
  HUMAN_REVIEW_REQUIRED: 'Human review required',
  READY_FOR_APPROVAL_REVIEW: 'Ready for approval review',
};

function suggestRouting(f: Finding | null, categoryHint = ''): RoutingFunction {
  const text = `${f?.category ?? ''} ${f?.title ?? ''} ${f?.rule_id ?? ''} ${categoryHint}`.toLowerCase();
  if (/(payment|invoice|net |late fee|interest|billing)/.test(text)) return 'Finance';
  if (/(data|privacy|ownership|ip |intellectual|derivative|usage)/.test(text)) return 'Data Governance';
  if (/(indemnif|liability|governing law|jurisdiction|venue|confidential)/.test(text)) return 'Legal';
  if (/(termination|renewal|notice|cancel|term|sla|scope)/.test(text)) return 'Procurement';
  return 'Policy Owner';
}

export function assessContractReadiness(
  review: ReviewResult,
  preview: ReviewPreviewResponse | null = null,
): ReadinessAssessment {
  const blockers: ReadinessBlocker[] = [];
  let hasEscalationOverride = false;

  // 1. Incomplete review or incomplete policy evaluations always block readiness.
  const cov = review.policy_coverage;
  const incompleteRuleIds = cov
    ? [...cov.partially_evaluated_rules, ...cov.unevaluated_rules]
    : [];
  const reviewIncomplete =
    review.status === 'PROCESSING' ||
    review.status === 'CREATED' ||
    review.status === 'PARTIAL' ||
    review.status === 'FAILED';

  if (reviewIncomplete && incompleteRuleIds.length === 0) {
    blockers.push({
      id: 'status-incomplete',
      findingId: null,
      title: `Review status is ${review.status}`,
      sectionLabel: 'Full document',
      ruleId: null,
      state: 'ANALYSIS_INCOMPLETE',
      reason: review.failed_stage
        ? `Pipeline stopped at stage ${review.failed_stage}. Complete review before approval routing.`
        : 'Analysis has not completed across all active checks.',
      routingFunction: 'Policy Owner',
    });
  }

  for (const rid of incompleteRuleIds) {
    const rule = review.playbook_snapshot?.rules.find(
      (r) => r.id.toUpperCase() === rid.toUpperCase(),
    );
    blockers.push({
      id: `incomplete-${rid}`,
      findingId: null,
      title: `Incomplete evaluation: ${rule?.category || rid}`,
      sectionLabel: 'Policy coverage',
      ruleId: rid,
      state: 'ANALYSIS_INCOMPLETE',
      reason: 'Policy rule was not fully evaluated; cannot be treated as compliant.',
      routingFunction: suggestRouting(null, rule?.category || ''),
    });
  }

  // 2. Evaluate binding findings (advisory-only observations do NOT block policy readiness).
  let advisoryCount = 0;
  for (const f of review.findings) {
    if (f.is_advisory || f.finding_status === 'OUTSIDE_PLAYBOOK') {
      advisoryCount += 1;
      continue;
    }
    if (f.finding_status === 'COMPLIANT') continue;
    // Only independently verified post-edit resolution clears an underlying deviation!
    if (f.post_edit_resolved === true) continue;

    const sectionLabel = formatSectionLabel(f);
    const routingFunction = suggestRouting(f);

    if (f.finding_status === 'INCOMPLETE') {
      blockers.push({
        id: `finding-${f.id}`,
        findingId: f.id,
        title: f.title,
        sectionLabel,
        ruleId: f.rule_id || null,
        state: 'ANALYSIS_INCOMPLETE',
        reason: 'Evaluation remained incomplete; requires retry or manual review.',
        routingFunction,
      });
      continue;
    }

    // Track mandatory escalation even if escalated or accepted via override (never fake org approval).
    if (f.mandatory_escalation) {
      const overrideNote =
        f.human_decision === 'ACCEPTED'
          ? 'Prototype override recorded (not authenticated organizational approval); post-edit resolution not yet verified.'
          : undefined;
      if (overrideNote) hasEscalationOverride = true;
      blockers.push({
        id: `finding-${f.id}`,
        findingId: f.id,
        title: f.title,
        sectionLabel,
        ruleId: f.rule_id || null,
        state: 'ESCALATION_REQUIRED',
        reason:
          f.human_decision === 'ESCALATED'
            ? 'Escalated for approval — issue remains unresolved.'
            : f.human_decision === 'REJECTED'
              ? 'Suggested edit rejected — underlying mandatory-escalation deviation remains unresolved.'
              : f.escalation_source === 'PLAYBOOK_POLICY'
                ? 'Active playbook policy requires mandatory escalation.'
                : 'Safety restriction requires elevated human review.',
        routingFunction,
        overrideDisclosure: overrideNote,
      });
      continue;
    }

    const bucket = resolveDecisionBucket(f);
    if (bucket === 'REQUEST_CLARIFICATION') {
      blockers.push({
        id: `finding-${f.id}`,
        findingId: f.id,
        title: f.title,
        sectionLabel,
        ruleId: f.rule_id || null,
        state: 'CLARIFICATION_REQUIRED',
        reason:
          f.unresolved_questions[0] ||
          'Missing business parameter or conflicting evidence requires clarification.',
        routingFunction,
      });
      continue;
    }

    // Binding deviation, missing clause, accepted-but-unverified edit, or human review finding.
    let reason = 'Requires reviewer confirmation before approval review.';
    if (f.human_decision === 'ACCEPTED' && !f.post_edit_resolved) {
      reason = 'Amendment accepted, but post-edit resolution has not been independently verified.';
    } else if (f.human_decision === 'REJECTED') {
      reason = 'Suggestion rejected — underlying contractual issue remains unresolved.';
    } else if (f.human_decision === 'ESCALATED') {
      reason = 'Escalated to reviewer — issue remains unresolved.';
    } else if (f.finding_status === 'MISSING_CLAUSE') {
      reason = 'Required provision appears absent and must be confirmed or added.';
    } else if (f.finding_status === 'DEVIATION') {
      reason =
        f.replacement_validation_status === 'VERIFIED'
          ? 'Verified suggestion pending acceptance and post-edit verification.'
          : 'Deviation requires human review and compliant replacement language.';
    }

    blockers.push({
      id: `finding-${f.id}`,
      findingId: f.id,
      title: f.title,
      sectionLabel,
      ruleId: f.rule_id || null,
      state: 'HUMAN_REVIEW_REQUIRED',
      reason,
      routingFunction,
    });
  }

  // 3. Overlapping amendment conflicts also block readiness.
  const conflicts = preview?.conflicts ?? review.edit_conflicts ?? [];
  for (const c of conflicts) {
    blockers.push({
      id: `conflict-${c.conflict_id}`,
      findingId: c.finding_ids[0] || null,
      title: `Overlapping edit conflict (${c.finding_ids.join(' & ')})`,
      sectionLabel: c.clause_id || 'Contract text',
      ruleId: null,
      state: 'HUMAN_REVIEW_REQUIRED',
      reason: 'Two proposed edits overlap and must be reconciled manually.',
      routingFunction: 'Legal',
    });
  }

  // Prioritize blockers highest -> lowest.
  const STATE_RANK: Record<Exclude<ReadinessState, 'READY_FOR_APPROVAL_REVIEW'>, number> = {
    ANALYSIS_INCOMPLETE: 1,
    ESCALATION_REQUIRED: 2,
    CLARIFICATION_REQUIRED: 3,
    HUMAN_REVIEW_REQUIRED: 4,
  };
  blockers.sort((a, b) => STATE_RANK[a.state] - STATE_RANK[b.state]);

  let state: ReadinessState = 'READY_FOR_APPROVAL_REVIEW';
  if (blockers.some((b) => b.state === 'ANALYSIS_INCOMPLETE')) {
    state = 'ANALYSIS_INCOMPLETE';
  } else if (blockers.some((b) => b.state === 'ESCALATION_REQUIRED')) {
    state = 'ESCALATION_REQUIRED';
  } else if (blockers.some((b) => b.state === 'CLARIFICATION_REQUIRED')) {
    state = 'CLARIFICATION_REQUIRED';
  } else if (blockers.length > 0) {
    state = 'HUMAN_REVIEW_REQUIRED';
  }

  const EXPLANATIONS: Record<ReadinessState, string> = {
    ANALYSIS_INCOMPLETE:
      'One or more active checks did not finish. Complete analysis before routing for approval review.',
    ESCALATION_REQUIRED:
      'Mandatory escalation items remain unresolved and block approval review.',
    CLARIFICATION_REQUIRED:
      'Missing policy parameters or conflicting contract wording require clarification before approval review.',
    HUMAN_REVIEW_REQUIRED:
      'Unresolved deviations, unverified amendments, or overlapping edits remain open for reviewer decision.',
    READY_FOR_APPROVAL_REVIEW:
      'No unresolved binding policy blockers remain. This reflects evaluated playbook rules only and does not establish general legal safety.',
  };

  return {
    state,
    label: READINESS_LABELS[state],
    explanation: EXPLANATIONS[state],
    totalBlockers: blockers.length,
    topBlockers: blockers.slice(0, 3),
    remainingBlockers: blockers.slice(3),
    advisoryCount,
    hasEscalationOverride,
  };
}
