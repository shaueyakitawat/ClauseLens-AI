import { ArrowUpRight, Scale } from 'lucide-react';
import type { CrossClauseConflict } from './crossClauseConsistency';
import { Badge } from '@/components/ui/badge';

interface CrossClauseConsistencyProps {
  conflicts: CrossClauseConflict[];
  evaluatedObligationCount: number;
  dataAvailable: boolean;
  onSelectFinding: (findingId: string) => void;
}

export function CrossClauseConsistency({
  conflicts,
  evaluatedObligationCount,
  dataAvailable,
  onSelectFinding,
}: CrossClauseConsistencyProps) {
  return (
    <section className="rounded-xl border border-border bg-surface p-4 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-start gap-2">
          <Scale className="mt-0.5 h-4 w-4 text-text-secondary shrink-0" />
          <div>
            <h2 className="text-[13.5px] font-semibold text-foreground">
              Cross-clause consistency
            </h2>
            <p className="text-[11.5px] text-text-muted">
              Contradictory contract provisions across verified extracted obligations (distinct from policy deviations and overlapping proposed edits).
            </p>
          </div>
        </div>
        <span className="font-mono text-[11px] text-text-muted">
          {conflicts.length} {conflicts.length === 1 ? 'conflict' : 'conflicts'}
          {dataAvailable ? ` · ${evaluatedObligationCount} verified obl.` : ''}
        </span>
      </div>

      {!dataAvailable ? (
        <div className="mt-3 rounded-md border border-border bg-background px-3 py-2.5 text-[12px] text-text-muted">
          Extracted obligation data is unavailable for this review; cross-clause consistency checks were skipped.
        </div>
      ) : conflicts.length === 0 ? (
        <div className="mt-3 rounded-md border border-border bg-background px-3 py-2.5 text-[12px] text-text-secondary">
          No conflicts detected among evaluated obligations.
        </div>
      ) : (
        <div className="mt-3 space-y-2.5">
          {conflicts.map((c) => (
            <div
              key={c.id}
              className="rounded-md border border-amber-200 bg-amber-50/40 p-3 text-[12px] space-y-2"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-foreground">{c.category}</span>
                <Badge variant="warning">
                  {c.severity === 'INCOMPATIBLE_UNIT' ? 'Unit mismatch' : 'Potential conflict'}
                </Badge>
              </div>
              <p className="text-[11.5px] text-text-secondary">{c.explanation}</p>
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                {([
                  {
                    section: c.firstSection,
                    val: c.firstValueLabel,
                    quote: c.firstQuote,
                    fid: c.firstFindingId,
                  },
                  {
                    section: c.secondSection,
                    val: c.secondValueLabel,
                    quote: c.secondQuote,
                    fid: c.secondFindingId,
                  },
                ]).map((side, idx) => (
                  <div
                    key={idx}
                    className="rounded border border-border bg-surface px-2.5 py-2 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[11px] text-foreground">
                        {side.section} · <span className="font-mono">{side.val}</span>
                      </span>
                      {side.fid && (
                        <button
                          type="button"
                          onClick={() => onSelectFinding(side.fid!)}
                          className="inline-flex items-center gap-0.5 text-[10.5px] font-medium text-primary hover:underline"
                        >
                          {side.fid}
                          <ArrowUpRight className="h-2.5 w-2.5" />
                        </button>
                      )}
                    </div>
                    <p className="text-[11px] text-text-secondary italic">
                      &ldquo;{side.quote}&rdquo;
                    </p>
                  </div>
                ))}
              </div>
              <p className="text-[11px] text-[#92400E]">
                Recommended action: {c.recommendedAction}
                {c.scopeNote ? ` ${c.scopeNote}` : ''}
              </p>
            </div>
          ))}
        </div>
      )}

      <p className="mt-3 border-t border-border pt-2 text-[10.5px] text-text-muted">
        Deterministic checks cover comparable numeric payment, notice, and same-party liability terms, plus explicit opposing ownership assignments. Absence of detected conflicts does not imply exhaustive legal verification.
      </p>
    </section>
  );
}
