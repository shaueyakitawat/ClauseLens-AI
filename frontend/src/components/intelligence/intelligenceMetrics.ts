/**
 * Pure deterministic metrics & graph builders for the Contract Intelligence Workspace.
 * Zero LLM calls, zero invented weights, zero hardcoded sample values.
 */

import type {
  EditConflict,
  Finding,
  ReviewPreviewResponse,
  ReviewResult,
  Severity,
} from '@/types/api';

export type RiskMapFilter =
  | 'all'
  | 'critical_high'
  | 'needs_attention'
  | 'accepted'
  | 'advisory';

export type DecisionBucket =
  | 'AUTO_SUGGEST'
  | 'MANDATORY_ESCALATION'
  | 'HUMAN_REVIEW'
  | 'REQUEST_CLARIFICATION'
  | 'INCOMPLETE'
  | 'COMPLIANT'
  | 'ADVISORY';

export interface RatioMetric {
  numerator: number;
  denominator: number;
  percentage: number | null;
  displayValue: string;
}

export interface TrustScorecardMetrics {
  policyCoverage: RatioMetric & {
    incompleteCount: number;
    notApplicableCount: number;
    totalEnabledRules: number;
  };
  evidenceVerification: RatioMetric & {
    missingClauseCount: number;
    unverifiedCount: number;
  };
  redlineVerification: RatioMetric & {
    requiresReviewCount: number;
    invalidCount: number;
    noReplacementCount: number;
  };
  humanIntervention: {
    totalUnresolved: number;
    humanReviewCount: number;
    mandatoryEscalationCount: number;
    clarificationCount: number;
    incompleteCount: number;
  };
  isPartial: boolean;
}

export interface RiskSectionNode {
  id: string;
  label: string;
  sublabel: string;
  isUnlocated: boolean;
  findingIds: string[];
}

export interface RiskFindingNode {
  id: string;
  findingId: string;
  title: string;
  shortTitle: string;
  sectionId: string;
  sectionLabel: string;
  ruleId: string | null;
  category: string;
  severity: Severity;
  decisionBucket: DecisionBucket;
  decisionLabel: string;
  findingStatus: Finding['finding_status'];
  humanDecision: Finding['human_decision'];
  isAdvisory: boolean;
  replacementStatus: Finding['replacement_validation_status'];
}

export interface RiskDecisionNode {
  id: DecisionBucket;
  label: string;
  findingIds: string[];
}

export interface RiskGraphData {
  sections: RiskSectionNode[];
  findings: RiskFindingNode[];
  decisions: RiskDecisionNode[];
  totalFindingsCount: number;
  unlocatedCount: number;
}

export interface ReviewImpactMetrics {
  originalDeviations: number;
  outstandingDeviations: number;
  acceptedAmendments: number;
  validatedResolutions: number;
  rejectedSuggestions: number;
  escalatedDecisions: number;
  mandatoryEscalationsRemaining: number;
  pendingDecisions: number;
  unresolvedConflicts: number;
  statement: string;
  baselineAvailable: boolean;
}

export interface AmendmentInsightsData {
  conflicts: EditConflict[];
  newlyIntroducedTerms: Array<{
    findingId: string;
    title: string;
    sectionLabel: string;
    terms: string[];
    proposedExcerpt: string | null;
  }>;
  unverifiedReplacements: Array<{
    findingId: string;
    title: string;
    sectionLabel: string;
    status: Finding['replacement_validation_status'];
    issues: string[];
  }>;
  unresolvedQuestions: Array<{
    findingId: string;
    title: string;
    sectionLabel: string;
    questions: string[];
  }>;
}

export interface PriorityItem {
  findingId: string;
  title: string;
  sectionLabel: string;
  ruleId: string | null;
  severity: Severity;
  reason: string;
  tier: number;
}

function makeRatio(numerator: number, denominator: number): RatioMetric {
  if (denominator <= 0) {
    return { numerator, denominator: 0, percentage: null, displayValue: 'N/A' };
  }
  const pct = Math.round((numerator / denominator) * 100);
  return {
    numerator,
    denominator,
    percentage: pct,
    displayValue: `${numerator}/${denominator}`,
  };
}

export function resolveDecisionBucket(f: Finding): DecisionBucket {
  if (f.finding_status === 'INCOMPLETE') return 'INCOMPLETE';
  if (f.is_advisory || f.finding_status === 'OUTSIDE_PLAYBOOK') return 'ADVISORY';
  const cat = f.decision_category;
  if (cat === 'MANDATORY_ESCALATION' || f.mandatory_escalation) return 'MANDATORY_ESCALATION';
  if (cat === 'REQUEST_CLARIFICATION') return 'REQUEST_CLARIFICATION';
  if (cat === 'AUTO_SUGGEST') return 'AUTO_SUGGEST';
  if (cat === 'COMPLIANT' || f.finding_status === 'COMPLIANT') return 'COMPLIANT';
  return 'HUMAN_REVIEW';
}

export const DECISION_BUCKET_LABELS: Record<DecisionBucket, string> = {
  AUTO_SUGGEST: 'Auto-suggest',
  MANDATORY_ESCALATION: 'Mandatory escalation',
  HUMAN_REVIEW: 'Human review',
  REQUEST_CLARIFICATION: 'Clarification needed',
  INCOMPLETE: 'Incomplete',
  COMPLIANT: 'Compliant',
  ADVISORY: 'Advisory',
};

export function formatSectionLabel(f: Finding): string {
  if (f.section_number && f.section_number.trim()) {
    return `Section ${f.section_number.trim()}`;
  }
  if (f.clause_id && f.clause_id.trim()) {
    return f.clause_id.trim();
  }
  return 'Unlocated / missing provision';
}

function truncateText(text: string, max = 38): string {
  const clean = text.trim();
  if (clean.length <= max) return clean;
  return `${clean.slice(0, max - 1).trimEnd()}…`;
}

export function isFindingUnresolved(f: Finding): boolean {
  if (f.finding_status === 'COMPLIANT') return false;
  if (f.human_decision === 'ACCEPTED' || f.human_decision === 'REJECTED') return false;
  return true;
}

export function computeTrustScorecard(review: ReviewResult): TrustScorecardMetrics {
  const cov = review.policy_coverage;
  const totalEnabled = cov
    ? cov.total_active_rules
    : review.playbook_snapshot
      ? review.playbook_snapshot.rules.filter((r) => r.enabled).length
      : review.summary.total_active_rules;
  const notApplicableCount = cov ? cov.not_applicable_rules.length : 0;
  const evaluatedCount = cov ? cov.evaluated_rules.length : review.summary.fully_evaluated_rules;
  const incompleteCount = cov
    ? cov.partially_evaluated_rules.length + cov.unevaluated_rules.length
    : Math.max(0, totalEnabled - notApplicableCount - evaluatedCount);
  const applicableDenom = Math.max(0, totalEnabled - notApplicableCount);

  // Evidence verification excludes genuinely MISSING_CLAUSE findings that have no source quote.
  let missingClauseCount = 0;
  let evDenominator = 0;
  let evVerified = 0;
  let evUnverified = 0;
  for (const f of review.findings) {
    const isMissingWithoutSource =
      f.finding_status === 'MISSING_CLAUSE' && !f.source_quote && f.evidence_verified !== true;
    if (isMissingWithoutSource) {
      missingClauseCount += 1;
      continue;
    }
    if (f.finding_status === 'INCOMPLETE' && f.evidence_verified == null) {
      continue;
    }
    evDenominator += 1;
    if (f.evidence_verified === true) {
      evVerified += 1;
    } else {
      evUnverified += 1;
    }
  }

  // Redline verification: denominator = generated replacement suggestions only.
  let repDenominator = 0;
  let repVerified = 0;
  let repNeedsReview = 0;
  let repInvalid = 0;
  let noReplacementCount = 0;
  for (const f of review.findings) {
    const hasRep = Boolean(f.suggested_replacement && f.suggested_replacement.trim());
    if (!hasRep) {
      noReplacementCount += 1;
      continue;
    }
    repDenominator += 1;
    if (f.replacement_validation_status === 'VERIFIED') {
      repVerified += 1;
    } else if (f.replacement_validation_status === 'INVALID') {
      repInvalid += 1;
    } else {
      repNeedsReview += 1;
    }
  }

  // Human intervention: distinct unresolved findings requiring HUMAN_REVIEW, MANDATORY_ESCALATION, or REQUEST_CLARIFICATION.
  let humanReviewCount = 0;
  let mandatoryEscalationCount = 0;
  let clarificationCount = 0;
  let incompleteFindingsCount = 0;
  for (const f of review.findings) {
    if (!isFindingUnresolved(f)) continue;
    if (f.finding_status === 'INCOMPLETE') {
      incompleteFindingsCount += 1;
      continue;
    }
    const bucket = resolveDecisionBucket(f);
    if (bucket === 'MANDATORY_ESCALATION') mandatoryEscalationCount += 1;
    else if (bucket === 'REQUEST_CLARIFICATION') clarificationCount += 1;
    else if (bucket === 'HUMAN_REVIEW' || bucket === 'ADVISORY') humanReviewCount += 1;
  }

  const isPartial =
    review.status === 'PARTIAL' ||
    review.status === 'FAILED' ||
    incompleteCount > 0 ||
    review.findings.some((f) => f.finding_status === 'INCOMPLETE');

  return {
    policyCoverage: {
      ...makeRatio(evaluatedCount, applicableDenom),
      incompleteCount,
      notApplicableCount,
      totalEnabledRules: totalEnabled,
    },
    evidenceVerification: {
      ...makeRatio(evVerified, evDenominator),
      missingClauseCount,
      unverifiedCount: evUnverified,
    },
    redlineVerification: {
      ...makeRatio(repVerified, repDenominator),
      requiresReviewCount: repNeedsReview,
      invalidCount: repInvalid,
      noReplacementCount,
    },
    humanIntervention: {
      totalUnresolved: humanReviewCount + mandatoryEscalationCount + clarificationCount,
      humanReviewCount,
      mandatoryEscalationCount,
      clarificationCount,
      incompleteCount: incompleteFindingsCount,
    },
    isPartial,
  };
}

export function filterFindingsForMap(findings: Finding[], filter: RiskMapFilter): Finding[] {
  switch (filter) {
    case 'critical_high':
      return findings.filter((f) => f.severity === 'CRITICAL' || f.severity === 'HIGH');
    case 'needs_attention':
      return findings.filter((f) => {
        if (!isFindingUnresolved(f)) return false;
        const b = resolveDecisionBucket(f);
        return (
          b === 'MANDATORY_ESCALATION' ||
          b === 'HUMAN_REVIEW' ||
          b === 'REQUEST_CLARIFICATION' ||
          b === 'INCOMPLETE'
        );
      });
    case 'accepted':
      return findings.filter((f) => f.human_decision === 'ACCEPTED');
    case 'advisory':
      return findings.filter((f) => f.is_advisory || f.finding_status === 'OUTSIDE_PLAYBOOK');
    default:
      return findings;
  }
}

const DECISION_ORDER: DecisionBucket[] = [
  'MANDATORY_ESCALATION',
  'HUMAN_REVIEW',
  'REQUEST_CLARIFICATION',
  'AUTO_SUGGEST',
  'ADVISORY',
  'INCOMPLETE',
  'COMPLIANT',
];

export function buildRiskGraph(review: ReviewResult, filter: RiskMapFilter): RiskGraphData {
  const filtered = filterFindingsForMap(review.findings, filter);
  const clauseById = new Map(review.clauses.map((c) => [c.id, c]));

  const sectionMap = new Map<string, RiskSectionNode>();
  const decisionMap = new Map<DecisionBucket, RiskDecisionNode>();
  const findingNodes: RiskFindingNode[] = [];
  let unlocatedCount = 0;

  for (const f of filtered) {
    const clause = f.clause_id ? clauseById.get(f.clause_id) : undefined;
    const isUnlocated =
      !clause &&
      (!f.section_number || !f.section_number.trim()) &&
      (!f.clause_id || !f.clause_id.trim());
    const sectionId = isUnlocated
      ? 'UNLOCATED'
      : clause
        ? clause.id
        : f.section_number?.trim() || f.clause_id!.trim();

    if (!sectionMap.has(sectionId)) {
      if (isUnlocated) {
        sectionMap.set('UNLOCATED', {
          id: 'UNLOCATED',
          label: 'Unlocated / missing provision',
          sublabel: 'No matched source section',
          isUnlocated: true,
          findingIds: [],
        });
      } else {
        const label = clause?.section_number
          ? `Section ${clause.section_number}`
          : f.section_number
            ? `Section ${f.section_number}`
            : sectionId;
        const sublabel = clause?.title
          ? truncateText(clause.title, 26)
          : truncateText(f.category, 26);
        sectionMap.set(sectionId, {
          id: sectionId,
          label,
          sublabel,
          isUnlocated: false,
          findingIds: [],
        });
      }
    }
    sectionMap.get(sectionId)!.findingIds.push(f.id);
    if (isUnlocated) unlocatedCount += 1;

    const bucket = resolveDecisionBucket(f);
    if (!decisionMap.has(bucket)) {
      decisionMap.set(bucket, {
        id: bucket,
        label: DECISION_BUCKET_LABELS[bucket],
        findingIds: [],
      });
    }
    decisionMap.get(bucket)!.findingIds.push(f.id);

    findingNodes.push({
      id: f.id,
      findingId: f.id,
      title: f.title,
      shortTitle: truncateText(f.title, 34),
      sectionId,
      sectionLabel: sectionMap.get(sectionId)!.label,
      ruleId: f.rule_id || null,
      category: f.category,
      severity: f.severity,
      decisionBucket: bucket,
      decisionLabel: DECISION_BUCKET_LABELS[bucket],
      findingStatus: f.finding_status,
      humanDecision: f.human_decision,
      isAdvisory: f.is_advisory || f.finding_status === 'OUTSIDE_PLAYBOOK',
      replacementStatus: f.replacement_validation_status,
    });
  }

  // Sort sections deterministically in contract order, keeping UNLOCATED at the bottom.
  const clauseOrder = new Map(review.clauses.map((c, idx) => [c.id, idx]));
  const sections = Array.from(sectionMap.values()).sort((a, b) => {
    if (a.isUnlocated) return 1;
    if (b.isUnlocated) return -1;
    const oa = clauseOrder.get(a.id) ?? 9999;
    const ob = clauseOrder.get(b.id) ?? 9999;
    if (oa !== ob) return oa - ob;
    return a.label.localeCompare(b.label, undefined, { numeric: true });
  });

  // Sort findings in section order so Bézier paths cross minimally.
  const secOrder = new Map(sections.map((s, idx) => [s.id, idx]));
  findingNodes.sort((a, b) => {
    const sa = secOrder.get(a.sectionId) ?? 999;
    const sb = secOrder.get(b.sectionId) ?? 999;
    if (sa !== sb) return sa - sb;
    return a.findingId.localeCompare(b.findingId, undefined, { numeric: true });
  });

  const decisions = DECISION_ORDER.filter((id) => decisionMap.has(id)).map(
    (id) => decisionMap.get(id)!,
  );

  return {
    sections,
    findings: findingNodes,
    decisions,
    totalFindingsCount: review.findings.length,
    unlocatedCount,
  };
}

export function computeReviewImpact(
  review: ReviewResult,
  preview: ReviewPreviewResponse | null,
): ReviewImpactMetrics {
  const bindingFindings = review.findings.filter(
    (f) => !f.is_advisory && f.finding_status !== 'OUTSIDE_PLAYBOOK',
  );
  const originalDeviations = bindingFindings.filter(
    (f) => f.finding_status === 'DEVIATION' || f.finding_status === 'MISSING_CLAUSE',
  ).length;
  const validatedResolutions = bindingFindings.filter((f) => f.post_edit_resolved === true).length;
  const outstandingDeviations = bindingFindings.filter(
    (f) =>
      (f.finding_status === 'DEVIATION' || f.finding_status === 'MISSING_CLAUSE') &&
      f.post_edit_resolved !== true,
  ).length;

  const acceptedAmendments = review.findings.filter((f) => f.human_decision === 'ACCEPTED').length;
  const rejectedSuggestions = review.findings.filter((f) => f.human_decision === 'REJECTED').length;
  const escalatedDecisions = review.findings.filter((f) => f.human_decision === 'ESCALATED').length;
  const mandatoryEscalationsRemaining = review.findings.filter(
    (f) =>
      f.mandatory_escalation &&
      f.human_decision !== 'ACCEPTED' &&
      f.human_decision !== 'REJECTED',
  ).length;
  const pendingDecisions = review.findings.filter(
    (f) => f.human_decision === 'PENDING' && f.finding_status !== 'COMPLIANT',
  ).length;
  const unresolvedConflicts = preview?.conflicts
    ? preview.conflicts.length
    : review.edit_conflicts
      ? review.edit_conflicts.length
      : 0;

  const amWord = acceptedAmendments === 1 ? 'amendment' : 'amendments';
  const resWord = validatedResolutions === 1 ? 'resolution' : 'resolutions';
  const decWord = pendingDecisions === 1 ? 'decision remains' : 'decisions remain';
  const statement = `${acceptedAmendments} ${amWord} accepted. ${validatedResolutions} independently verified ${resWord}. ${pendingDecisions} ${decWord} pending.`;

  return {
    originalDeviations,
    outstandingDeviations,
    acceptedAmendments,
    validatedResolutions,
    rejectedSuggestions,
    escalatedDecisions,
    mandatoryEscalationsRemaining,
    pendingDecisions,
    unresolvedConflicts,
    statement,
    baselineAvailable: review.findings.length > 0 || review.status === 'COMPLETED',
  };
}

export function computeAmendmentInsights(
  review: ReviewResult,
  preview: ReviewPreviewResponse | null,
): AmendmentInsightsData {
  const conflicts = preview?.conflicts ?? review.edit_conflicts ?? [];
  const newlyIntroducedTerms: AmendmentInsightsData['newlyIntroducedTerms'] = [];
  const unverifiedReplacements: AmendmentInsightsData['unverifiedReplacements'] = [];
  const unresolvedQuestions: AmendmentInsightsData['unresolvedQuestions'] = [];

  for (const f of review.findings) {
    const sectionLabel = formatSectionLabel(f);
    const rv = f.redline_validation;
    if (rv?.newly_introduced_terms && rv.newly_introduced_terms.length > 0) {
      newlyIntroducedTerms.push({
        findingId: f.id,
        title: f.title,
        sectionLabel,
        terms: rv.newly_introduced_terms,
        proposedExcerpt: f.suggested_replacement ? truncateText(f.suggested_replacement, 120) : null,
      });
    }

    const hasRep = Boolean(f.suggested_replacement && f.suggested_replacement.trim());
    if (
      hasRep &&
      (f.replacement_validation_status === 'REQUIRES_REVIEW' ||
        f.replacement_validation_status === 'INVALID')
    ) {
      unverifiedReplacements.push({
        findingId: f.id,
        title: f.title,
        sectionLabel,
        status: f.replacement_validation_status,
        issues: rv?.remaining_issues?.length
          ? rv.remaining_issues
          : rv?.validation_explanation
            ? [rv.validation_explanation]
            : ['Replacement requires human review before acceptance.'],
      });
    }

    const qs = Array.from(
      new Set([
        ...(f.unresolved_questions || []),
        ...(rv?.remaining_issues || []).filter((i) => i.includes('?')),
      ]),
    );
    if (qs.length > 0 && isFindingUnresolved(f)) {
      unresolvedQuestions.push({
        findingId: f.id,
        title: f.title,
        sectionLabel,
        questions: qs,
      });
    }
  }

  return {
    conflicts,
    newlyIntroducedTerms,
    unverifiedReplacements,
    unresolvedQuestions,
  };
}

/**
 * Deterministic top-3 review priorities (no invented risk weights, no LLM).
 * Order:
 * 1. Explicit mandatory escalation
 * 2. Critical unresolved findings
 * 3. Unverified material amendments
 * 4. High-severity unresolved findings
 * 5. Outstanding clarifications
 */
export function computeReviewPriorities(findings: Finding[], limit = 3): PriorityItem[] {
  const candidates: PriorityItem[] = [];
  for (const f of findings) {
    if (!isFindingUnresolved(f)) continue;
    const hasRep = Boolean(f.suggested_replacement && f.suggested_replacement.trim());
    const unverifiedRep = hasRep && f.replacement_validation_status !== 'VERIFIED';

    let tier = 99;
    let reason = '';
    if (f.mandatory_escalation) {
      tier = 1;
      reason =
        f.escalation_source === 'PLAYBOOK_POLICY'
          ? 'Mandatory playbook escalation'
          : 'Mandatory escalation required';
    } else if (f.severity === 'CRITICAL') {
      tier = 2;
      reason = 'Critical unresolved finding';
    } else if (unverifiedRep) {
      tier = 3;
      reason = `Unverified amendment (${f.replacement_validation_status})`;
    } else if (f.severity === 'HIGH') {
      tier = 4;
      reason = 'High-severity unresolved finding';
    } else if (resolveDecisionBucket(f) === 'REQUEST_CLARIFICATION') {
      tier = 5;
      reason = 'Clarification required before drafting';
    }

    if (tier < 99) {
      candidates.push({
        findingId: f.id,
        title: f.title,
        sectionLabel: formatSectionLabel(f),
        ruleId: f.rule_id || null,
        severity: f.severity,
        reason,
        tier,
      });
    }
  }

  candidates.sort((a, b) => {
    if (a.tier !== b.tier) return a.tier - b.tier;
    return a.findingId.localeCompare(b.findingId, undefined, { numeric: true });
  });
  return candidates.slice(0, limit);
}
