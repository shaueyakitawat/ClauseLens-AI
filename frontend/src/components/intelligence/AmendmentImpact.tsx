import { useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  ChevronDown,
  ChevronRight,
  FileWarning,
  GitMerge,
  HelpCircle,
} from 'lucide-react';
import type { AmendmentInsightsData } from './intelligenceMetrics';
import { Badge } from '@/components/ui/badge';

interface AmendmentImpactProps {
  insights: AmendmentInsightsData;
  onSelectFinding: (findingId: string) => void;
}

function GroupBlock({
  icon,
  title,
  count,
  defaultOpen = true,
  children,
}: {
  icon: React.ReactNode;
  title: string;
  count: number;
  defaultOpen?: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen && count > 0);
  return (
    <div className="rounded-md border border-border bg-background/50">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-[12px] font-medium text-foreground hover:bg-background"
      >
        <span className="flex items-center gap-1.5 min-w-0">
          {open ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-text-muted" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-text-muted" />
          )}
          {icon}
          <span className="truncate">{title}</span>
        </span>
        <Badge variant={count > 0 ? 'warning' : 'outline'}>{count}</Badge>
      </button>
      {open && <div className="border-t border-border px-3 py-2 space-y-2">{children}</div>}
    </div>
  );
}

export function AmendmentImpact({ insights, onSelectFinding }: AmendmentImpactProps) {
  const totalFlags =
    insights.conflicts.length +
    insights.newlyIntroducedTerms.length +
    insights.unverifiedReplacements.length +
    insights.unresolvedQuestions.length;

  return (
    <section className="rounded-xl border border-border bg-surface p-4 shadow-card">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 className="text-[13.5px] font-semibold text-foreground">Amendment impact</h2>
          <p className="text-[11.5px] text-text-muted">
            Conflicts, added commercial terms, unverified edits, and open questions.
          </p>
        </div>
        <span className="font-mono text-[11px] text-text-muted">
          {totalFlags} {totalFlags === 1 ? 'item' : 'items'}
        </span>
      </div>

      <div className="mt-3 space-y-2">
        <GroupBlock
          icon={<GitMerge className="h-3.5 w-3.5 text-critical shrink-0" />}
          title="Overlapping suggested edits"
          count={insights.conflicts.length}
        >
          {insights.conflicts.length === 0 ? (
            <p className="text-[11.5px] text-text-muted">
              No overlapping edit spans detected across current proposed amendments.
            </p>
          ) : (
            insights.conflicts.map((c) => (
              <div
                key={c.conflict_id}
                className="rounded border border-red-200 bg-red-50/70 px-2.5 py-2 text-[11.5px]"
              >
                <p className="font-medium text-[#B91C1C]">
                  Conflict in {c.clause_id || 'contract text'}: {c.reason}
                </p>
                <p className="mt-0.5 text-[11px] text-[#991B1B]">
                  Accepting overlapping edits requires manual reconciliation.
                </p>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {c.finding_ids.map((fid) => (
                    <button
                      key={fid}
                      type="button"
                      onClick={() => onSelectFinding(fid)}
                      className="inline-flex items-center gap-0.5 rounded border border-red-200 bg-white px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-[#B91C1C] hover:bg-red-50"
                    >
                      {fid}
                      <ArrowUpRight className="h-2.5 w-2.5" />
                    </button>
                  ))}
                </div>
              </div>
            ))
          )}
        </GroupBlock>

        <GroupBlock
          icon={<AlertTriangle className="h-3.5 w-3.5 text-warning shrink-0" />}
          title="Newly introduced commercial language"
          count={insights.newlyIntroducedTerms.length}
        >
          {insights.newlyIntroducedTerms.length === 0 ? (
            <p className="text-[11.5px] text-text-muted">
              Validator did not detect additional commercial keywords in proposed amendments.
            </p>
          ) : (
            insights.newlyIntroducedTerms.map((item) => (
              <div
                key={item.findingId}
                className="rounded border border-amber-200 bg-amber-50/60 px-2.5 py-2 text-[11.5px]"
              >
                <div className="flex items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectFinding(item.findingId)}
                    className="inline-flex items-center gap-1 font-medium text-foreground hover:text-primary text-left"
                  >
                    <span className="font-mono text-[10.5px] text-text-muted">{item.findingId}</span>
                    {item.title}
                    <ArrowUpRight className="h-3 w-3 shrink-0" />
                  </button>
                  <span className="shrink-0 text-[10.5px] text-text-muted">{item.sectionLabel}</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1">
                  {item.terms.map((t) => (
                    <Badge key={t} variant="warning">
                      {t}
                    </Badge>
                  ))}
                </div>
                {item.proposedExcerpt && (
                  <p className="mt-1 text-[11px] text-text-secondary italic">
                    &ldquo;{item.proposedExcerpt}&rdquo;
                  </p>
                )}
              </div>
            ))
          )}
        </GroupBlock>

        <GroupBlock
          icon={<FileWarning className="h-3.5 w-3.5 text-high shrink-0" />}
          title="Unverified replacements"
          count={insights.unverifiedReplacements.length}
        >
          {insights.unverifiedReplacements.length === 0 ? (
            <p className="text-[11.5px] text-text-muted">
              No proposed replacements are flagged invalid or requiring further validation.
            </p>
          ) : (
            insights.unverifiedReplacements.map((item) => (
              <div
                key={item.findingId}
                className="rounded border border-border bg-surface px-2.5 py-2 text-[11.5px]"
              >
                <div className="flex items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectFinding(item.findingId)}
                    className="inline-flex items-center gap-1 font-medium text-foreground hover:text-primary text-left"
                  >
                    <span className="font-mono text-[10.5px] text-text-muted">{item.findingId}</span>
                    {item.title}
                    <ArrowUpRight className="h-3 w-3 shrink-0" />
                  </button>
                  <Badge variant={item.status === 'INVALID' ? 'critical' : 'warning'}>
                    {item.status === 'INVALID' ? 'Invalid' : 'Requires review'}
                  </Badge>
                </div>
                <p className="mt-1 text-[11px] text-text-secondary">{item.issues[0]}</p>
              </div>
            ))
          )}
        </GroupBlock>

        <GroupBlock
          icon={<HelpCircle className="h-3.5 w-3.5 text-info shrink-0" />}
          title="Unresolved questions"
          count={insights.unresolvedQuestions.length}
        >
          {insights.unresolvedQuestions.length === 0 ? (
            <p className="text-[11.5px] text-text-muted">
              No open clarification questions recorded on unresolved findings.
            </p>
          ) : (
            insights.unresolvedQuestions.map((item) => (
              <div
                key={item.findingId}
                className="rounded border border-blue-200/80 bg-blue-50/40 px-2.5 py-2 text-[11.5px]"
              >
                <div className="flex items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectFinding(item.findingId)}
                    className="inline-flex items-center gap-1 font-medium text-foreground hover:text-primary text-left"
                  >
                    <span className="font-mono text-[10.5px] text-text-muted">{item.findingId}</span>
                    {item.title}
                    <ArrowUpRight className="h-3 w-3 shrink-0" />
                  </button>
                  <span className="shrink-0 text-[10.5px] text-text-muted">{item.sectionLabel}</span>
                </div>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-text-secondary">
                  {item.questions.map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ul>
              </div>
            ))
          )}
        </GroupBlock>
      </div>

      <p className="mt-3 border-t border-border pt-2.5 text-[10.5px] leading-snug text-text-muted">
        Absence of detected conflicts or new terms reflects automated checks only and does not guarantee legal safety.
      </p>
    </section>
  );
}
