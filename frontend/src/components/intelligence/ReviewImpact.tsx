import type { ReviewImpactMetrics } from './intelligenceMetrics';
import { cn } from '@/utils/cn';

interface ReviewImpactProps {
  impact: ReviewImpactMetrics;
}

export function ReviewImpact({ impact }: ReviewImpactProps) {
  const maxRef = Math.max(
    1,
    impact.originalDeviations,
    impact.pendingDecisions,
    impact.acceptedAmendments,
    impact.validatedResolutions,
  );

  const rows: Array<{
    label: string;
    value: number;
    tone: string;
    note?: string;
  }> = [
    {
      label: 'Original deviations',
      value: impact.originalDeviations,
      tone: 'bg-slate-400',
      note: 'Immutable baseline',
    },
    {
      label: 'Outstanding deviations',
      value: impact.outstandingDeviations,
      tone: impact.outstandingDeviations > 0 ? 'bg-high' : 'bg-success',
      note: 'Not yet post-edit resolved',
    },
    {
      label: 'Accepted amendments',
      value: impact.acceptedAmendments,
      tone: 'bg-primary',
      note: 'Not auto-counted as resolved',
    },
    {
      label: 'Independently validated resolutions',
      value: impact.validatedResolutions,
      tone: 'bg-success',
      note: 'Backend post-edit check passed',
    },
    {
      label: 'Mandatory escalations remaining',
      value: impact.mandatoryEscalationsRemaining,
      tone: impact.mandatoryEscalationsRemaining > 0 ? 'bg-critical' : 'bg-slate-300',
    },
    {
      label: 'Pending human decisions',
      value: impact.pendingDecisions,
      tone: impact.pendingDecisions > 0 ? 'bg-warning' : 'bg-slate-300',
    },
    {
      label: 'Unresolved amendment conflicts',
      value: impact.unresolvedConflicts,
      tone: impact.unresolvedConflicts > 0 ? 'bg-critical' : 'bg-slate-300',
    },
  ];

  return (
    <section className="rounded-xl border border-border bg-surface p-4 shadow-card">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 className="text-[13.5px] font-semibold text-foreground">
            Before &amp; after review impact
          </h2>
          <p className="text-[11.5px] text-text-muted">
            Original immutable analysis vs. current reviewed draft.
          </p>
        </div>
        {impact.rejectedSuggestions > 0 && (
          <span className="rounded border border-border bg-background px-2 py-0.5 text-[11px] text-text-secondary">
            {impact.rejectedSuggestions} rejected
          </span>
        )}
      </div>

      {!impact.baselineAvailable ? (
        <div className="mt-3 rounded-md border border-border bg-background px-3 py-2.5 text-[12px] text-text-muted">
          Baseline comparison is unavailable for this review state.
        </div>
      ) : (
        <>
          <div className="mt-3 rounded-md border border-indigo-100 bg-primary-subtle/60 px-3 py-2 text-[12px] font-medium text-foreground">
            {impact.statement}
          </div>

          <div className="mt-3 space-y-2.5">
            {rows.map((r) => (
              <div key={r.label} className="space-y-1">
                <div className="flex items-center justify-between gap-2 text-[12px]">
                  <span className="text-text-secondary">
                    {r.label}
                    {r.note ? (
                      <span className="ml-1.5 text-[10.5px] text-text-muted">({r.note})</span>
                    ) : null}
                  </span>
                  <span className="font-mono font-semibold text-foreground">{r.value}</span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-background">
                  <div
                    className={cn('h-full rounded-full transition-all duration-300', r.tone)}
                    style={{
                      width: r.value === 0 ? '0%' : `${Math.max(4, Math.min(100, (r.value / maxRef) * 100))}%`,
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      <p className="mt-3 border-t border-border pt-2.5 text-[10.5px] leading-snug text-text-muted">
        Accepted or rejected decisions never mark an issue resolved on their own. Only backend-verified post-edit checks increment validated resolutions.
      </p>
    </section>
  );
}
