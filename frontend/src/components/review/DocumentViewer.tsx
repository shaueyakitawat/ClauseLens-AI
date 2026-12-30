import { useEffect, useMemo, useRef, type ReactNode } from 'react';
import { AlertTriangle, ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { WordDiff } from './WordDiff';
import type { Finding, ReviewPreviewResponse } from '@/types/api';
import { codePointOffsetToUtf16 } from '@/utils/format';
import { cn } from '@/utils/cn';

export type DocumentViewMode = 'original' | 'redlines' | 'revised';

interface DocumentViewerProps {
  title: string;
  originalText: string;
  preview: ReviewPreviewResponse | null;
  findings: Finding[];
  selectedFindingId: string | null;
  mode: DocumentViewMode;
  onModeChange: (mode: DocumentViewMode) => void;
  onSelectFinding: (findingId: string) => void;
  onPrevFinding: () => void;
  onNextFinding: () => void;
  jumpToken: number;
}

interface HighlightSpan {
  start: number;
  end: number;
  finding: Finding;
  isRedlineSpan: boolean;
}

function highlightClasses(finding: Finding, isSelected: boolean): string {
  if (finding.human_decision === 'ACCEPTED') {
    return cn(
      'bg-emerald-50 border-b-2 border-emerald-400 text-foreground',
      isSelected && 'ring-2 ring-emerald-500/40 bg-emerald-100/80',
    );
  }
  if (finding.is_advisory || finding.finding_status === 'OUTSIDE_PLAYBOOK') {
    return cn(
      'bg-blue-50 border-b-2 border-blue-300 text-foreground',
      isSelected && 'ring-2 ring-blue-500/40 bg-blue-100/80',
    );
  }
  if (finding.finding_status === 'DEVIATION' && (finding.severity === 'CRITICAL' || finding.severity === 'HIGH')) {
    return cn(
      'bg-red-50/90 border-b-2 border-red-300 text-foreground',
      isSelected && 'ring-2 ring-red-500/35 bg-red-100/80',
    );
  }
  if (finding.finding_status === 'COMPLIANT') {
    return cn(
      'bg-emerald-50/60 border-b border-emerald-200 text-foreground',
      isSelected && 'ring-2 ring-emerald-500/35 bg-emerald-100/70',
    );
  }
  return cn(
    'bg-amber-50/90 border-b-2 border-amber-300 text-foreground',
    isSelected && 'ring-2 ring-amber-500/40 bg-amber-100/80',
  );
}

/**
 * Resolve non-overlapping renderable highlight segments using UTF-16 indices
 * translated from Python Unicode code-point offsets.
 * Selected finding takes precedence when spans overlap.
 */
function buildNonOverlappingSegments(
  text: string,
  spans: HighlightSpan[],
  selectedId: string | null,
): Array<{ start: number; end: number; finding: Finding | null; isRedlineSpan: boolean }> {
  if (!spans.length) {
    return [{ start: 0, end: text.length, finding: null, isRedlineSpan: false }];
  }

  // Sort: selected first, then earlier start, then shorter span (more specific).
  const prioritized = [...spans].sort((a, b) => {
    const aSel = a.finding.id === selectedId ? 0 : 1;
    const bSel = b.finding.id === selectedId ? 0 : 1;
    if (aSel !== bSel) return aSel - bSel;
    if (a.start !== b.start) return a.start - b.start;
    return a.end - a.start - (b.end - b.start);
  });

  const accepted: HighlightSpan[] = [];
  for (const cand of prioritized) {
    if (cand.start < 0 || cand.end <= cand.start || cand.end > text.length) continue;
    const overlaps = accepted.some((k) => cand.start < k.end && k.start < cand.end);
    if (!overlaps) accepted.push(cand);
  }
  accepted.sort((a, b) => a.start - b.start);

  const segments: Array<{ start: number; end: number; finding: Finding | null; isRedlineSpan: boolean }> = [];
  let cursor = 0;
  for (const span of accepted) {
    if (span.start > cursor) {
      segments.push({ start: cursor, end: span.start, finding: null, isRedlineSpan: false });
    }
    segments.push({
      start: span.start,
      end: span.end,
      finding: span.finding,
      isRedlineSpan: span.isRedlineSpan,
    });
    cursor = span.end;
  }
  if (cursor < text.length) {
    segments.push({ start: cursor, end: text.length, finding: null, isRedlineSpan: false });
  }
  return segments;
}

export function DocumentViewer({
  title,
  originalText,
  preview,
  findings,
  selectedFindingId,
  mode,
  onModeChange,
  onSelectFinding,
  onPrevFinding,
  onNextFinding,
  jumpToken,
}: DocumentViewerProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const selectedRef = useRef<HTMLElement | null>(null);

  const selectedFinding = useMemo(
    () => findings.find((f) => f.id === selectedFindingId) || null,
    [findings, selectedFindingId],
  );

  // Build UTF-16 highlight spans from verified Python offsets.
  const spans = useMemo<HighlightSpan[]>(() => {
    const out: HighlightSpan[] = [];
    for (const f of findings) {
      if (mode === 'redlines' && f.suggested_replacement && f.target_start != null && f.target_end != null) {
        const s = codePointOffsetToUtf16(originalText, f.target_start);
        const e = codePointOffsetToUtf16(originalText, f.target_end);
        if (e > s && e <= originalText.length) {
          out.push({ start: s, end: e, finding: f, isRedlineSpan: true });
          continue;
        }
      }
      if (f.evidence_verified && f.evidence_start != null && f.evidence_end != null) {
        const s = codePointOffsetToUtf16(originalText, f.evidence_start);
        const e = codePointOffsetToUtf16(originalText, f.evidence_end);
        if (e > s && e <= originalText.length) {
          out.push({ start: s, end: e, finding: f, isRedlineSpan: false });
        }
      }
    }
    return out;
  }, [findings, mode, originalText]);

  const segments = useMemo(
    () => buildNonOverlappingSegments(originalText, spans, selectedFindingId),
    [originalText, spans, selectedFindingId],
  );

  // Scroll to highlighted evidence when selection or explicit jump changes.
  useEffect(() => {
    if (mode === 'revised') return;
    const el = selectedRef.current;
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [selectedFindingId, jumpToken, mode]);

  const selectedIndex = findings.findIndex((f) => f.id === selectedFindingId);
  const selectedUnmatched =
    selectedFinding &&
    selectedFinding.finding_status !== 'MISSING_CLAUSE' &&
    (selectedFinding.evidence_verified === false ||
      selectedFinding.evidence_start == null ||
      selectedFinding.evidence_end == null);

  const renderTextWithFormatting = (chunk: string, keyPrefix: string): ReactNode => {
    return chunk;
    // Note: originalText preserves exact newline/paragraph breaks via whitespace-pre-wrap.
    void keyPrefix;
  };

  return (
    <div className="flex h-full min-w-0 flex-col bg-background">
      {/* Compact Document Toolbar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border bg-surface px-4 py-2">
        <div className="inline-flex rounded-[7px] border border-border bg-background p-0.5" role="tablist" aria-label="Document view mode">
          {([
            { id: 'original', label: 'Original' },
            { id: 'redlines', label: 'Redlines' },
            { id: 'revised', label: 'Revised' },
          ] as const).map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={mode === item.id}
              onClick={() => onModeChange(item.id)}
              className={cn(
                'rounded-[5px] px-2.5 py-1 text-[12px] font-medium transition-colors',
                mode === item.id
                  ? 'bg-surface text-foreground shadow-sm'
                  : 'text-text-secondary hover:text-foreground',
              )}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1.5">
          <span className="hidden sm:inline font-mono text-[11px] text-text-muted mr-1">
            {findings.length > 0 && selectedIndex >= 0
              ? `${selectedIndex + 1} / ${findings.length}`
              : '—'}
          </span>
          <Button
            variant="secondary"
            size="xs"
            onClick={onPrevFinding}
            disabled={findings.length === 0}
            aria-label="Previous finding"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
            Prev
          </Button>
          <Button
            variant="secondary"
            size="xs"
            onClick={onNextFinding}
            disabled={findings.length === 0}
            aria-label="Next finding"
          >
            Next
            <ChevronRight className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* Scrollable Document Surface */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto pane-scroll px-5 py-6 lg:px-8">
        <article className="mx-auto max-w-[780px] rounded-lg border border-border bg-surface px-8 py-9 shadow-[0_1px_3px_rgba(15,23,42,0.04)]">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div>
              <p className="text-[11px] font-medium uppercase tracking-wide text-text-muted">
                {mode === 'revised'
                  ? 'Reconstructed Preview (Accepted Changes Only)'
                  : mode === 'redlines'
                    ? 'Proposed Word-Level Redlines'
                    : 'Original Counterparty Agreement'}
              </p>
              <h2 className="text-[15px] font-semibold text-foreground">{title}</h2>
            </div>
            {mode === 'revised' && preview?.is_draft && (
              <span className="rounded-[5px] border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-[#B45309]">
                Draft — unresolved items remain
              </span>
            )}
          </div>

          {selectedUnmatched && mode !== 'revised' && (
            <div className="mb-4 flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] text-[#92400E]">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                Source quote for <strong>{selectedFinding?.id}</strong> could not be matched verbatim in the original contract. Inspect the evidence text in the inspector instead.
              </span>
            </div>
          )}

          {mode === 'revised' && (
            <div className="space-y-4">
              {preview && preview.conflicts.length > 0 && (
                <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12px] text-[#B91C1C]">
                  {preview.conflicts.length} overlapping edit conflict(s) detected. Resolve conflicts before accepting both edits.
                </div>
              )}
              <div className="mb-2 flex flex-wrap gap-3 text-[11.5px] text-text-secondary">
                <span>
                  Accepted: <strong className="text-success font-mono">{preview?.accepted_edits.length ?? 0}</strong>
                </span>
                <span>
                  Pending: <strong className="text-foreground font-mono">{preview?.pending_edits.length ?? 0}</strong>
                </span>
                <span>
                  Rejected: <strong className="text-foreground font-mono">{preview?.rejected_edits.length ?? 0}</strong>
                </span>
                <span>
                  Escalated: <strong className="text-warning font-mono">{preview?.escalated_findings.length ?? 0}</strong>
                </span>
              </div>
              <div className="font-serif text-[14.5px] leading-[1.75] text-foreground whitespace-pre-wrap">
                {preview ? preview.revised_text : originalText}
              </div>
            </div>
          )}

          {mode !== 'revised' && (
            <div className="font-serif text-[14.5px] leading-[1.78] text-foreground whitespace-pre-wrap">
              {segments.map((seg, idx) => {
                const slice = originalText.slice(seg.start, seg.end);
                if (!seg.finding) {
                  return <span key={idx}>{renderTextWithFormatting(slice, String(idx))}</span>;
                }
                const f = seg.finding;
                const isSelected = f.id === selectedFindingId;
                const classes = highlightClasses(f, isSelected);

                if (mode === 'redlines' && seg.isRedlineSpan && f.suggested_replacement) {
                  return (
                    <mark
                      key={`${idx}-${f.id}`}
                      ref={isSelected ? selectedRef : undefined}
                      role="button"
                      tabIndex={0}
                      onClick={() => onSelectFinding(f.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onSelectFinding(f.id);
                        }
                      }}
                      title={`${f.id}: ${f.title} (${f.human_decision})`}
                      className={cn(
                        'cursor-pointer rounded-[3px] px-0.5 transition-all',
                        isSelected
                          ? 'bg-primary-subtle/80 ring-2 ring-primary/35'
                          : 'bg-slate-50 hover:bg-primary-subtle/50',
                      )}
                    >
                      <WordDiff original={slice} proposed={f.suggested_replacement} />
                    </mark>
                  );
                }

                return (
                  <mark
                    key={`${idx}-${f.id}`}
                    ref={isSelected ? selectedRef : undefined}
                    role="button"
                    tabIndex={0}
                    onClick={() => onSelectFinding(f.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        onSelectFinding(f.id);
                      }
                    }}
                    title={`${f.id}: ${f.title} (${f.severity})`}
                    className={cn(
                      'cursor-pointer rounded-[3px] px-0.5 transition-all',
                      classes,
                    )}
                  >
                    {slice}
                  </mark>
                );
              })}
            </div>
          )}
        </article>
      </div>
    </div>
  );
}
