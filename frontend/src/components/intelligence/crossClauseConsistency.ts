/**
 * Bounded deterministic cross-clause consistency checker using extracted obligations.
 *
 * Strictly distinguishes:
 * - Contradictory contract provisions (this module)
 * - Overlapping proposed text edits (edit_conflicts in redline_service)
 * - Deviations from company policy (findings)
 *
 * Never compares unrelated obligation types that merely share the same unit.
 * Never declares which conflicting clause prevails.
 */

import type { ExtractedObligation, ReviewResult } from '@/types/api';

export interface CrossClauseConflict {
  id: string;
  category: string;
  obligationType: string;
  severity: 'POTENTIAL_CONFLICT' | 'INCOMPATIBLE_UNIT';
  firstSection: string;
  firstClauseId: string;
  firstQuote: string;
  firstValueLabel: string;
  firstFindingId: string | null;
  secondSection: string;
  secondClauseId: string;
  secondQuote: string;
  secondValueLabel: string;
  secondFindingId: string | null;
  explanation: string;
  recommendedAction: string;
  scopeNote: string | null;
}

const COMPARABLE_NUMERIC_TYPES = new Set([
  'PAYMENT_DUE_PERIOD',
  'TERMINATION_FOR_CONVENIENCE_NOTICE',
  'NON_RENEWAL_NOTICE_PERIOD',
  'LIABILITY_CAP_FEE_PERIOD',
]);

const TYPE_LABELS: Record<string, string> = {
  PAYMENT_DUE_PERIOD: 'Inconsistent payment periods',
  TERMINATION_FOR_CONVENIENCE_NOTICE: 'Conflicting termination-for-convenience notice periods',
  NON_RENEWAL_NOTICE_PERIOD: 'Conflicting non-renewal notice periods',
  LIABILITY_CAP_FEE_PERIOD: 'Conflicting liability cap fee periods',
  DATA_OWNERSHIP: 'Opposing data ownership claims',
};

function normText(s: string | null | undefined): string {
  return (s || '').trim().toLowerCase().replace(/\s+/g, ' ');
}

function normUnit(u: string | null | undefined): string {
  const clean = normText(u).replace(/ /g, '_');
  const map: Record<string, string> = {
    day: 'days',
    days: 'days',
    calendar_day: 'calendar_days',
    calendar_days: 'calendar_days',
    business_day: 'business_days',
    business_days: 'business_days',
    month: 'months',
    months: 'months',
    year: 'years',
    years: 'years',
    week: 'weeks',
    weeks: 'weeks',
  };
  return map[clean] || clean;
}

function formatParty(p: string | null | undefined): string | null {
  const n = normText(p);
  if (!n) return null;
  if (n.includes('both') || n.includes('mutual') || n.includes('each')) return 'mutual';
  return n;
}

function isDistinctPassage(a: ExtractedObligation, b: ExtractedObligation): boolean {
  if (a.clause_id !== b.clause_id) return true;
  if (
    a.source_start != null &&
    a.source_end != null &&
    b.source_start != null &&
    b.source_end != null
  ) {
    return a.source_end <= b.source_start || b.source_end <= a.source_start;
  }
  return false;
}

function findLinkedFindingId(review: ReviewResult, ob: ExtractedObligation): string | null {
  const byOb = review.findings.find((f) => f.obligation_id === ob.obligation_id);
  if (byOb) return byOb.id;
  const byClause = review.findings.find((f) => f.clause_id === ob.clause_id);
  return byClause ? byClause.id : null;
}

export function detectCrossClauseConflicts(review: ReviewResult): {
  conflicts: CrossClauseConflict[];
  evaluatedObligationCount: number;
  dataAvailable: boolean;
} {
  const clauses = review.extraction?.clauses;
  if (!clauses || clauses.length === 0) {
    return { conflicts: [], evaluatedObligationCount: 0, dataAvailable: false };
  }

  const sectionLabelByClause = new Map<string, string>();
  const allObs: ExtractedObligation[] = [];
  for (const cl of clauses) {
    sectionLabelByClause.set(
      cl.clause_id,
      cl.section_number ? `Section ${cl.section_number}` : cl.heading || cl.clause_id,
    );
    for (const ob of cl.obligations) {
      // Never fabricate contradictions without verified source evidence!
      if (!ob.evidence_verified || !ob.source_quote || !ob.source_quote.trim()) continue;
      allObs.push(ob);
    }
  }

  const byType = new Map<string, ExtractedObligation[]>();
  for (const ob of allObs) {
    const t = (ob.obligation_type || '').trim().toUpperCase();
    if (!COMPARABLE_NUMERIC_TYPES.has(t) && t !== 'DATA_OWNERSHIP') continue;
    if (!byType.has(t)) byType.set(t, []);
    byType.get(t)!.push(ob);
  }

  const conflicts: CrossClauseConflict[] = [];
  const seenPairs = new Set<string>();

  for (const [obType, list] of byType.entries()) {
    for (let i = 0; i < list.length; i += 1) {
      for (let j = i + 1; j < list.length; j += 1) {
        const a = list[i];
        const b = list[j];
        if (!isDistinctPassage(a, b)) continue;

        const pairKey = [a.obligation_id, b.obligation_id].sort().join('::');
        if (seenPairs.has(pairKey)) continue;

        const partyA = formatParty(a.subject_party);
        const partyB = formatParty(b.subject_party);
        // Do NOT classify provisions governing different parties as contradictory without scope evidence.
        if (
          obType !== 'DATA_OWNERSHIP' &&
          partyA &&
          partyB &&
          partyA !== partyB &&
          partyA !== 'mutual' &&
          partyB !== 'mutual'
        ) {
          continue;
        }
        // For liability caps, require the same established party scope.
        if (obType === 'LIABILITY_CAP_FEE_PERIOD' && (!partyA || !partyB || partyA !== partyB)) {
          continue;
        }

        // Different conditional triggers (e.g., breach vs convenience or special condition) must not falsely collide.
        const condA = normText(a.condition);
        const condB = normText(b.condition);
        if (condA && condB && condA !== condB) {
          continue;
        }

        const secA = sectionLabelByClause.get(a.clause_id) || a.clause_id;
        const secB = sectionLabelByClause.get(b.clause_id) || b.clause_id;
        const hasExceptionsOrCond = Boolean(
          condA || condB || a.exceptions.length > 0 || b.exceptions.length > 0,
        );
        const scopeNote = hasExceptionsOrCond
          ? 'One or both passages include conditions/exceptions; precedence requires legal review.'
          : null;

        if (obType === 'DATA_OWNERSHIP') {
          // Only flag opposing ownership when structured subject_party explicitly names two DIFFERENT owners!
          if (!partyA || !partyB || partyA === partyB || partyA === 'mutual' || partyB === 'mutual') {
            continue;
          }
          seenPairs.add(pairKey);
          conflicts.push({
            id: `cc-${conflicts.length + 1}`,
            category: TYPE_LABELS.DATA_OWNERSHIP,
            obligationType: obType,
            severity: 'POTENTIAL_CONFLICT',
            firstSection: secA,
            firstClauseId: a.clause_id,
            firstQuote: a.source_quote!,
            firstValueLabel: `Owner: ${a.subject_party}`,
            firstFindingId: findLinkedFindingId(review, a),
            secondSection: secB,
            secondClauseId: b.clause_id,
            secondQuote: b.source_quote!,
            secondValueLabel: `Owner: ${b.subject_party}`,
            secondFindingId: findLinkedFindingId(review, b),
            explanation: `${secA} assigns data ownership to '${a.subject_party}', while ${secB} assigns ownership to '${b.subject_party}'.`,
            recommendedAction: 'Confirm which ownership clause governs and harmonize scope/exceptions.',
            scopeNote,
          });
          continue;
        }

        // Numeric comparable obligation checks
        if (
          typeof a.value !== 'number' ||
          typeof b.value !== 'number'
        ) {
          continue;
        }
        const unitA = normUnit(a.unit);
        const unitB = normUnit(b.unit);
        if (!unitA || !unitB) continue;

        if (unitA !== unitB) {
          seenPairs.add(pairKey);
          conflicts.push({
            id: `cc-${conflicts.length + 1}`,
            category: TYPE_LABELS[obType] || obType,
            obligationType: obType,
            severity: 'INCOMPATIBLE_UNIT',
            firstSection: secA,
            firstClauseId: a.clause_id,
            firstQuote: a.source_quote!,
            firstValueLabel: `${a.value} ${unitA}`,
            firstFindingId: findLinkedFindingId(review, a),
            secondSection: secB,
            secondClauseId: b.clause_id,
            secondQuote: b.source_quote!,
            secondValueLabel: `${b.value} ${unitB}`,
            secondFindingId: findLinkedFindingId(review, b),
            explanation: `Potential conflict: ${secA} states ${a.value} ${unitA} while ${secB} states ${b.value} ${unitB} (incompatible units — no silent conversion performed).`,
            recommendedAction: 'Align measurement unit qualifiers and confirm governing requirement.',
            scopeNote,
          });
          continue;
        }

        if (a.value !== b.value) {
          seenPairs.add(pairKey);
          conflicts.push({
            id: `cc-${conflicts.length + 1}`,
            category: TYPE_LABELS[obType] || obType,
            obligationType: obType,
            severity: 'POTENTIAL_CONFLICT',
            firstSection: secA,
            firstClauseId: a.clause_id,
            firstQuote: a.source_quote!,
            firstValueLabel: `${a.value} ${unitA}`,
            firstFindingId: findLinkedFindingId(review, a),
            secondSection: secB,
            secondClauseId: b.clause_id,
            secondQuote: b.source_quote!,
            secondValueLabel: `${b.value} ${unitB}`,
            secondFindingId: findLinkedFindingId(review, b),
            explanation: `${secA} specifies ${a.value} ${unitA} while ${secB} specifies ${b.value} ${unitB} for ${obType}.`,
            recommendedAction: 'Reconcile conflicting terms in the contract text; system does not decide which clause prevails.',
            scopeNote,
          });
        }
      }
    }
  }

  return {
    conflicts,
    evaluatedObligationCount: allObs.length,
    dataAvailable: true,
  };
}
