import { useMemo, useState } from 'react';
import { AlertTriangle, ArrowRight } from 'lucide-react';
import type { ReviewPreviewResponse, ReviewResult } from '@/types/api';
import { Badge } from '@/components/ui/badge';
import { AmendmentImpact } from './AmendmentImpact';
import { ContractReadinessPanel } from './ContractReadinessPanel';
import { ContractRiskMap } from './ContractRiskMap';
import { detectCrossClauseConflicts } from './crossClauseConsistency';
import { CrossClauseConsistency } from './CrossClauseConsistencyPanel';
import {
  buildRiskGraph,
  computeAmendmentInsights,
  computeReviewImpact,
  computeReviewPriorities,
  computeTrustScorecard,
  type RiskMapFilter,
} from './intelligenceMetrics';
import { assessContractReadiness } from './readinessAssessment';
import { ReviewImpact } from './ReviewImpact';
import { TrustScorecard } from './TrustScorecard';

interface ContractIntelligenceProps {
  review: ReviewResult;
  preview: ReviewPreviewResponse | null;
  onSelectFinding: (findingId: string) => void;
}

export function ContractIntelligence({
  review,
  preview,
  onSelectFinding,
}: ContractIntelligenceProps) {
  const [filter, setFilter] = useState<RiskMapFilter>('all');

  const scorecard = useMemo(() => computeTrustScorecard(review), [review]);
  const readiness = useMemo(() => assessContractReadiness(review, preview), [review, preview]);
  const consistency = useMemo(() => detectCrossClauseConflicts(review), [review]);
  const graph = useMemo(() => buildRiskGraph(review, filter), [review, filter]);
  const impact = useMemo(() => computeReviewImpact(review, preview), [review, preview]);
  const insights = useMemo(() => computeAmendmentInsights(review, preview), [review, preview]);
  const priorities = useMemo(() => computeReviewPriorities(review.findings, 3), [review.findings]);

  return (
    <div className="flex-1 overflow-y-auto overflow-x-hidden pane-scroll bg-background">
      <div className="mx-auto max-w-[1440px] space-y-4 px-4 py-4 sm:px-5">
        {/* Heading */}
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-[16px] font-semibold text-foreground">
              Contract Intelligence
            </h2>
            <p className="text-[12px] text-text-muted">
              Structured verification metrics, section-to-decision risk map, and amendment impact derived deterministically from this review.
            </p>
          </div>
          <span className="font-mono text-[11px] text-text-muted">
            Zero extra AI calls · Live review state
          </span>
        </div>

        {/* Partial review notice */}
        {scorecard.isPartial && (
          <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] text-[#92400E]">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              Metrics reflect incomplete analysis ({review.status}). Incomplete policy evaluations and unverified evidence are never treated as 100% compliant.
            </span>
          </div>
        )}

        {/* Top: Contract Readiness Assessment */}
        <ContractReadinessPanel assessment={readiness} onSelectFinding={onSelectFinding} />

        {/* Verification Scorecard (Bento row) */}
        <TrustScorecard metrics={scorecard} />

        {/* Show Review Priorities only when Readiness has no overlapping blocker list */}
        {priorities.length > 0 && readiness.totalBlockers === 0 && (
          <section className="rounded-xl border border-border bg-surface px-4 py-3 shadow-card">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[12.5px] font-semibold text-foreground">
                Review priorities
              </h3>
              <span className="text-[10.5px] text-text-muted">
                Deterministic order: escalation → critical → unverified edit → high → clarification
              </span>
            </div>
            <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-3">
              {priorities.map((p, idx) => (
                <button
                  key={p.findingId}
                  type="button"
                  onClick={() => onSelectFinding(p.findingId)}
                  className="group flex items-start justify-between gap-2 rounded-lg border border-border bg-background/60 px-3 py-2 text-left transition-all duration-150 hover:border-primary/40 hover:bg-primary-subtle/30"
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-[10.5px] font-semibold text-text-muted">
                        #{idx + 1} · {p.findingId}
                      </span>
                      <Badge
                        variant={
                          p.severity === 'CRITICAL'
                            ? 'critical'
                            : p.severity === 'HIGH'
                              ? 'high'
                              : 'warning'
                        }
                      >
                        {p.severity}
                      </Badge>
                    </div>
                    <p className="truncate text-[12px] font-medium text-foreground">
                      {p.title}
                    </p>
                    <p className="text-[11px] text-text-muted">
                      {p.sectionLabel} · {p.reason}
                    </p>
                  </div>
                  <ArrowRight className="mt-1 h-3.5 w-3.5 shrink-0 text-text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-primary" />
                </button>
              ))}
            </div>
          </section>
        )}

        {/* Middle: Interactive Risk Relationship Map */}
        <ContractRiskMap
          graph={graph}
          filter={filter}
          onFilterChange={setFilter}
          onSelectFinding={onSelectFinding}
        />

        {/* Bottom: Before/After Review Impact & Amendment Impact */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <ReviewImpact impact={impact} />
          <AmendmentImpact insights={insights} onSelectFinding={onSelectFinding} />
        </div>

        {/* Cross-Clause Consistency */}
        <CrossClauseConsistency
          conflicts={consistency.conflicts}
          evaluatedObligationCount={consistency.evaluatedObligationCount}
          dataAvailable={consistency.dataAvailable}
          onSelectFinding={onSelectFinding}
        />
      </div>
    </div>
  );
}
