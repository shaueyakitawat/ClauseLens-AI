import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Search, ShieldCheck } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import type { Finding, PolicyCoverageReport } from '@/types/api';
import { humanizeLabel } from '@/utils/format';
import { cn } from '@/utils/cn';

type FilterKey =
  | 'ALL'
  | 'OPEN'
  | 'CRITICAL'
  | 'NEEDS_REVIEW'
  | 'ACCEPTED'
  | 'ESCALATED'
  | 'ADVISORY';

const FILTERS: Array<{ key: FilterKey; label: string }> = [
  { key: 'ALL', label: 'All' },
  { key: 'OPEN', label: 'Open' },
  { key: 'CRITICAL', label: 'Critical' },
  { key: 'NEEDS_REVIEW', label: 'Needs review' },
  { key: 'ACCEPTED', label: 'Accepted' },
  { key: 'ESCALATED', label: 'Escalated' },
  { key: 'ADVISORY', label: 'Advisory' },
];

interface FindingsNavigatorProps {
  findings: Finding[];
  coverage?: PolicyCoverageReport | null;
  selectedId: string | null;
  onSelect: (findingId: string) => void;
}

function severityDot(severity: string): string {
  switch (severity) {
    case 'CRITICAL':
      return 'bg-[#DC2626]';
    case 'HIGH':
      return 'bg-[#EA580C]';
    case 'MEDIUM':
      return 'bg-[#D97706]';
    case 'LOW':
      return 'bg-[#2563EB]';
    default:
      return 'bg-slate-400';
  }
}

function decisionPill(
  finding: Finding,
): { label: string; variant: 'success' | 'neutral' | 'warning' | 'info' | 'critical' | 'default' } {
  if (finding.human_decision === 'ACCEPTED') {
    return { label: finding.post_edit_resolved ? 'Resolved' : 'Accepted', variant: 'success' };
  }
  if (finding.human_decision === 'REJECTED') {
    return { label: 'Rejected', variant: 'neutral' };
  }
  if (finding.human_decision === 'ESCALATED') {
    return { label: 'Escalated', variant: 'critical' };
  }
  if (finding.human_decision === 'EDITED') {
    return { label: 'Edited', variant: 'info' };
  }
  switch (finding.decision_category) {
    case 'AUTO_SUGGEST':
      return { label: 'Auto-suggested', variant: 'success' };
    case 'MANDATORY_ESCALATION':
      return { label: 'Escalation required', variant: 'critical' };
    case 'REQUEST_CLARIFICATION':
      return { label: 'Clarification needed', variant: 'info' };
    case 'COMPLIANT':
      return { label: 'Compliant', variant: 'success' };
    case 'HUMAN_REVIEW':
      return { label: 'Needs review', variant: 'warning' };
    default:
      if (finding.finding_status === 'COMPLIANT') return { label: 'Compliant', variant: 'success' };
      if (finding.mandatory_escalation) return { label: 'Escalation required', variant: 'critical' };
      return { label: 'Needs review', variant: 'warning' };
  }
}

export function FindingsNavigator({
  findings,
  coverage,
  selectedId,
  onSelect,
}: FindingsNavigatorProps) {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<FilterKey>('ALL');
  const [coverageOpen, setCoverageOpen] = useState(false);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return findings.filter((f) => {
      if (filter === 'OPEN') {
        if (f.finding_status === 'COMPLIANT' || f.human_decision === 'ACCEPTED' || f.human_decision === 'REJECTED') {
          return false;
        }
      } else if (filter === 'CRITICAL') {
        if (f.severity !== 'CRITICAL' && f.severity !== 'HIGH') return false;
      } else if (filter === 'NEEDS_REVIEW') {
        if (!f.requires_human_review && f.finding_status !== 'HUMAN_REVIEW') return false;
      } else if (filter === 'ACCEPTED') {
        if (f.human_decision !== 'ACCEPTED') return false;
      } else if (filter === 'ESCALATED') {
        if (f.human_decision !== 'ESCALATED' && !f.mandatory_escalation) return false;
      } else if (filter === 'ADVISORY') {
        if (!f.is_advisory && f.finding_status !== 'OUTSIDE_PLAYBOOK') return false;
      }

      if (!q) return true;
      return (
        f.title.toLowerCase().includes(q) ||
        f.category.toLowerCase().includes(q) ||
        (f.rule_id || '').toLowerCase().includes(q) ||
        (f.section_number || '').toLowerCase().includes(q)
      );
    });
  }, [findings, filter, query]);

  const grouped = useMemo(() => {
    const map = new Map<string, Finding[]>();
    for (const f of filtered) {
      const key = f.section_number ? `Section ${f.section_number}` : 'Unanchored / General';
      const arr = map.get(key) || [];
      arr.push(f);
      map.set(key, arr);
    }
    return Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true }));
  }, [filtered]);

  return (
    <div className="flex h-full flex-col bg-surface border-r border-border">
      {/* Header */}
      <div className="shrink-0 border-b border-border px-3.5 py-3 space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-[13px] font-semibold text-foreground">Findings</h2>
          <span className="font-mono text-[11px] text-text-muted">
            {filtered.length} / {findings.length}
          </span>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-text-muted" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search findings or rule..."
            className="h-7.5 w-full rounded-[6px] border border-border bg-background pl-8 pr-2.5 py-1 text-[12px] text-foreground placeholder:text-text-muted focus:border-primary focus:bg-surface focus:outline-none"
          />
        </div>

        <div className="flex flex-wrap gap-1">
          {FILTERS.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => setFilter(item.key)}
              className={cn(
                'rounded-[5px] px-2 py-0.5 text-[11px] font-medium transition-colors',
                filter === item.key
                  ? 'bg-primary text-white'
                  : 'bg-background text-text-secondary hover:bg-slate-200/70 hover:text-foreground',
              )}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {/* Findings List */}
      <div className="flex-1 overflow-y-auto pane-scroll">
        {grouped.length === 0 ? (
          <div className="px-4 py-10 text-center text-[12px] text-text-muted">
            No findings match the current filter.
          </div>
        ) : (
          grouped.map(([sectionLabel, items]) => (
            <div key={sectionLabel}>
              <div className="sticky top-0 z-10 border-b border-border bg-background/95 backdrop-blur px-3.5 py-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-text-muted">
                {sectionLabel}
              </div>
              <ul className="divide-y divide-border/70">
                {items.map((f) => {
                  const selected = f.id === selectedId;
                  const pill = decisionPill(f);
                  return (
                    <li key={f.id}>
                      <button
                        type="button"
                        onClick={() => onSelect(f.id)}
                        className={cn(
                          'relative w-full text-left px-3.5 py-2.5 transition-colors hover:bg-slate-50',
                          selected && 'bg-primary-subtle/80 hover:bg-primary-subtle',
                        )}
                      >
                        {selected && (
                          <span
                            className="absolute inset-y-0 left-0 w-[3px] bg-primary"
                            aria-hidden="true"
                          />
                        )}
                        <div className="flex items-start gap-2">
                          <span
                            className={cn('mt-1.5 h-2 w-2 rounded-full shrink-0', severityDot(f.severity))}
                            title={`Severity: ${f.severity}`}
                          />
                          <div className="min-w-0 flex-1 space-y-1">
                            <p className="text-[12.5px] font-medium leading-snug text-foreground line-clamp-2">
                              {f.title}
                            </p>
                            <div className="flex flex-wrap items-center gap-1.5">
                              {f.rule_id && (
                                <span className="font-mono text-[10.5px] text-text-muted">
                                  {f.rule_id}
                                </span>
                              )}
                              <Badge variant={pill.variant} className="px-1.5 py-0 text-[10px]">
                                {pill.label}
                              </Badge>
                              <span className="text-[10.5px] text-text-muted">
                                {humanizeLabel(f.confidence_level)} conf.
                              </span>
                            </div>
                          </div>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))
        )}
      </div>

      {/* Collapsible Policy Coverage Footer */}
      {coverage && (
        <div className="shrink-0 border-t border-border bg-background/60">
          <button
            type="button"
            onClick={() => setCoverageOpen((v) => !v)}
            className="flex w-full items-center justify-between px-3.5 py-2.5 text-[12px] font-medium text-foreground hover:bg-slate-100/80"
          >
            <span className="flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5 text-primary" />
              Policy Coverage
            </span>
            <span className="flex items-center gap-1.5 font-mono text-[11px] text-text-muted">
              {coverage.evaluated_rules.length}/{coverage.total_active_rules}
              {coverageOpen ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
            </span>
          </button>

          {coverageOpen && (
            <div className="max-h-48 overflow-y-auto pane-scroll border-t border-border px-3.5 py-2 space-y-1.5">
              <p className="text-[10.5px] text-text-muted">
                Evaluation state vs. business resolution tracked separately.
              </p>
              {coverage.items.map((item) => (
                <div
                  key={item.rule_id}
                  className="flex items-center justify-between gap-2 text-[11px]"
                >
                  <span className="truncate text-foreground">
                    <span className="font-mono text-text-muted mr-1">{item.rule_id}</span>
                    {item.category}
                  </span>
                  <span className="flex items-center gap-1 shrink-0 font-mono text-[10px]">
                    <span
                      className={cn(
                        item.coverage_state === 'EVALUATED'
                          ? 'text-success'
                          : item.coverage_state === 'NOT_APPLICABLE'
                            ? 'text-text-muted'
                            : item.coverage_state === 'INCOMPLETE' || item.coverage_state === 'UNEVALUATED'
                              ? 'text-critical'
                              : 'text-warning',
                      )}
                    >
                      {item.coverage_state === 'MISSING_CLAUSE'
                        ? 'Missing info'
                        : item.coverage_state === 'NOT_APPLICABLE'
                          ? 'Not applicable'
                          : item.coverage_state === 'INCOMPLETE'
                            ? 'Incomplete'
                            : item.coverage_state === 'UNEVALUATED'
                              ? 'Incomplete'
                              : item.status === 'HUMAN_REVIEW'
                                ? 'Needs review'
                                : 'Evaluated'}
                    </span>
                    <span className="text-text-muted">/</span>
                    <span
                      className={cn(
                        item.business_resolution === 'RESOLVED'
                          ? 'text-success'
                          : item.business_resolution === 'ESCALATED'
                            ? 'text-critical'
                            : 'text-text-secondary',
                      )}
                    >
                      {item.business_resolution}
                    </span>
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
