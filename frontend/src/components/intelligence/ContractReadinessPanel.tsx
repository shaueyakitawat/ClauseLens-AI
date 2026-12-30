import { useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ShieldAlert,
} from 'lucide-react';
import type { ReadinessAssessment, ReadinessState } from './readinessAssessment';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/utils/cn';

interface ContractReadinessPanelProps {
  assessment: ReadinessAssessment;
  onSelectFinding: (findingId: string) => void;
}

const STATE_STYLE: Record<
  ReadinessState,
  { badge: 'critical' | 'warning' | 'info' | 'success'; icon: React.ReactNode; border: string; bg: string }
> = {
  ANALYSIS_INCOMPLETE: {
    badge: 'warning',
    icon: <AlertTriangle className="h-4 w-4 text-warning shrink-0" />,
    border: 'border-amber-200',
    bg: 'bg-amber-50/40',
  },
  ESCALATION_REQUIRED: {
    badge: 'critical',
    icon: <ShieldAlert className="h-4 w-4 text-critical shrink-0" />,
    border: 'border-red-200',
    bg: 'bg-red-50/30',
  },
  CLARIFICATION_REQUIRED: {
    badge: 'info',
    icon: <AlertCircle className="h-4 w-4 text-info shrink-0" />,
    border: 'border-blue-200',
    bg: 'bg-blue-50/30',
  },
  HUMAN_REVIEW_REQUIRED: {
    badge: 'warning',
    icon: <AlertTriangle className="h-4 w-4 text-warning shrink-0" />,
    border: 'border-amber-200',
    bg: 'bg-amber-50/25',
  },
  READY_FOR_APPROVAL_REVIEW: {
    badge: 'success',
    icon: <CheckCircle2 className="h-4 w-4 text-success shrink-0" />,
    border: 'border-emerald-200',
    bg: 'bg-emerald-50/30',
  },
};

export function ContractReadinessPanel({
  assessment,
  onSelectFinding,
}: ContractReadinessPanelProps) {
  const [showAll, setShowAll] = useState(false);
  const st = STATE_STYLE[assessment.state];

  const renderBlocker = (b: ReadinessAssessment['topBlockers'][number]) => {
    const clickable = Boolean(b.findingId);
    const body = (
      <div className="flex w-full items-start justify-between gap-2 text-left">
        <div className="min-w-0 space-y-0.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {b.findingId && (
              <span className="font-mono text-[10.5px] font-semibold text-text-muted">
                {b.findingId}
              </span>
            )}
            <span className="text-[12px] font-medium text-foreground">{b.title}</span>
            <span className="rounded border border-border bg-surface px-1.5 py-0.5 text-[10px] text-text-secondary">
              Suggested routing: {b.routingFunction}
            </span>
          </div>
          <p className="text-[11px] text-text-secondary">
            {b.sectionLabel}
            {b.ruleId ? ` · ${b.ruleId}` : ''} · {b.reason}
          </p>
          {b.overrideDisclosure && (
            <p className="text-[10.5px] text-[#92400E]">{b.overrideDisclosure}</p>
          )}
        </div>
        {clickable && (
          <ArrowRight className="mt-1 h-3.5 w-3.5 shrink-0 text-text-muted" />
        )}
      </div>
    );

    if (clickable) {
      return (
        <button
          key={b.id}
          type="button"
          onClick={() => onSelectFinding(b.findingId!)}
          className="w-full rounded-md border border-border bg-surface px-3 py-2 transition-colors hover:border-primary/40 hover:bg-primary-subtle/20"
        >
          {body}
        </button>
      );
    }
    return (
      <div key={b.id} className="rounded-md border border-border bg-surface px-3 py-2">
        {body}
      </div>
    );
  };

  return (
    <section className={cn('rounded-xl border px-4 py-3.5 shadow-card', st.border, st.bg)}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-start gap-2 min-w-0">
          <div className="mt-0.5">{st.icon}</div>
          <div className="space-y-0.5">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-[13.5px] font-semibold text-foreground">
                Contract readiness
              </h3>
              <Badge variant={st.badge}>{assessment.label}</Badge>
              <span className="font-mono text-[11px] text-text-muted">
                {assessment.totalBlockers}{' '}
                {assessment.totalBlockers === 1 ? 'blocker' : 'blockers'}
              </span>
            </div>
            <p className="text-[12px] text-text-secondary">{assessment.explanation}</p>
          </div>
        </div>
        {assessment.advisoryCount > 0 && (
          <span className="text-[11px] text-text-muted shrink-0">
            {assessment.advisoryCount} advisory observation{assessment.advisoryCount === 1 ? '' : 's'} (non-blocking)
          </span>
        )}
      </div>

      {assessment.topBlockers.length > 0 && (
        <div className="mt-3 space-y-1.5">
          {assessment.topBlockers.map(renderBlocker)}

          {assessment.remainingBlockers.length > 0 && (
            <div className="pt-1">
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="inline-flex items-center gap-1 text-[11.5px] font-medium text-primary hover:underline"
              >
                {showAll ? (
                  <ChevronDown className="h-3.5 w-3.5" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" />
                )}
                {showAll
                  ? 'Hide remaining blockers'
                  : `Show ${assessment.remainingBlockers.length} more blocker${assessment.remainingBlockers.length === 1 ? '' : 's'}`}
              </button>
              {showAll && (
                <div className="mt-1.5 space-y-1.5">
                  {assessment.remainingBlockers.map(renderBlocker)}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <p className="mt-2.5 text-[10.5px] text-text-muted">
        Routing labels are suggested review functions only, not authenticated organizational approval requirements.
      </p>
    </section>
  );
}
