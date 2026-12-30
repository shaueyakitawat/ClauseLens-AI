import { useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Loader2,
  RefreshCw,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import type { ExecutionEvent, ReviewResult } from '@/types/api';
import { formatDuration, humanizeLabel } from '@/utils/format';
import { cn } from '@/utils/cn';

interface ProcessingViewProps {
  review: ReviewResult;
  trace: ExecutionEvent[];
  onRetry: () => void;
}

const STAGE_LABELS: Record<string, string> = {
  QUEUED: 'Reading document',
  CLAUSE_EXTRACTION: 'Extracting contractual obligations',
  TOOL_ORCHESTRATION: 'Retrieving playbook rules & executing policy checks',
  SEMANTIC_REVIEW: 'Reviewing semantic obligations & preparing edits',
  POLICY_RECONCILIATION: 'Validating evidence & reconciling policy coverage',
  COMPLETED: 'Completed',
  PARTIAL: 'Completed with warnings',
  FAILED: 'Analysis failed',
};

const SOURCE_BADGE: Record<string, { label: string; variant: 'default' | 'neutral' | 'info' | 'warning' }> = {
  GEMINI_REQUESTED: { label: 'Model tool call', variant: 'default' },
  ORCHESTRATOR: { label: 'Agent step', variant: 'info' },
  DETERMINISTIC_VALIDATOR: { label: 'Validator', variant: 'neutral' },
  FALLBACK: { label: 'Fallback', variant: 'warning' },
};

export function ProcessingView({ review, trace, onRetry }: ProcessingViewProps) {
  const [elapsedSec, setElapsedSec] = useState(0);
  const isFailed = review.status === 'FAILED';

  useEffect(() => {
    if (isFailed) return;
    const start = new Date(review.created_at).getTime();
    const tick = () => {
      setElapsedSec(Math.max(0, Math.floor((Date.now() - start) / 1000)));
    };
    tick();
    const id = window.setInterval(tick, 500);
    return () => window.clearInterval(id);
  }, [review.created_at, isFailed]);

  const docTitle = String(review.contract_metadata?.title || 'Contract Agreement');
  const stageText = STAGE_LABELS[review.current_stage || ''] || humanizeLabel(review.current_stage || 'Processing');

  return (
    <div className="mx-auto w-full max-w-3xl px-6 py-10 space-y-6">
      <div className="rounded-lg border border-border bg-surface p-6 shadow-[0_1px_2px_rgba(0,0,0,0.03)] space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              {isFailed ? (
                <AlertCircle className="h-4.5 w-4.5 text-critical" />
              ) : (
                <Loader2 className="h-4.5 w-4.5 animate-spin text-primary" />
              )}
              <h1 className="text-[17px] font-semibold text-foreground">
                {isFailed ? 'Contract analysis could not be completed.' : 'Analyzing contract'}
              </h1>
            </div>
            <p className="text-[13px] text-text-secondary">
              {docTitle} &middot; <span className="font-mono text-[11.5px] text-text-muted">{review.review_id}</span>
            </p>
          </div>
          <div className="flex items-center gap-1.5 rounded-md border border-border bg-background px-2.5 py-1 text-[12px] font-mono text-text-secondary">
            <Clock className="h-3.5 w-3.5" />
            {isFailed
              ? formatDuration(review.total_duration_ms)
              : `${elapsedSec}s elapsed`}
          </div>
        </div>

        {!isFailed && (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-[12.5px]">
              <span className="font-medium text-foreground">{stageText}</span>
              <span className="text-text-muted">Live backend trace</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div className="h-full w-1/3 rounded-full bg-primary animate-indeterminate" />
            </div>
          </div>
        )}

        {isFailed && (
          <div className="space-y-3 rounded-md border border-red-200 bg-red-50 p-4">
            <p className="text-[13px] font-medium text-[#B91C1C]">
              {review.processing_errors.join(' ') || 'An unexpected error interrupted processing.'}
            </p>
            <p className="text-[12px] text-[#991B1B]">
              Failed checks are never treated as compliant. You can retry the review below.
            </p>
            <Button size="sm" onClick={onRetry}>
              <RefreshCw className="h-3.5 w-3.5" />
              Return to New Review
            </Button>
          </div>
        )}
      </div>

      <div className="rounded-lg border border-border bg-surface shadow-[0_1px_2px_rgba(0,0,0,0.03)] overflow-hidden">
        <div className="flex items-center justify-between border-b border-border px-5 py-3">
          <h2 className="text-[13px] font-semibold text-foreground">
            Live Agent Activity
          </h2>
          <span className="text-[11.5px] font-mono text-text-muted">
            {trace.length} event{trace.length === 1 ? '' : 's'}
          </span>
        </div>

        {trace.length === 0 ? (
          <div className="px-5 py-8 text-center text-[12.5px] text-text-muted">
            Waiting for initial parser &amp; extraction events...
          </div>
        ) : (
          <ul className="divide-y divide-border">
            {trace.map((evt) => {
              const src = SOURCE_BADGE[evt.execution_source] || {
                label: evt.execution_source,
                variant: 'neutral' as const,
              };
              const summaryText =
                typeof evt.safe_output_summary?.summary === 'string'
                  ? evt.safe_output_summary.summary
                  : evt.error_message || null;
              return (
                <li key={evt.id} className="flex items-start gap-3 px-5 py-3">
                  <div className="mt-0.5 shrink-0">
                    {evt.status === 'SUCCESS' ? (
                      <CheckCircle2 className="h-4 w-4 text-success" />
                    ) : evt.status === 'FAILED' ? (
                      <AlertCircle className="h-4 w-4 text-critical" />
                    ) : (
                      <Loader2 className="h-4 w-4 animate-spin text-primary" />
                    )}
                  </div>
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[11px] text-text-muted">
                        #{String(evt.sequence_number).padStart(2, '0')}
                      </span>
                      <span className="text-[12.5px] font-medium text-foreground">
                        {humanizeLabel(evt.step_name.replace(/^tool:/, ''))}
                      </span>
                      <Badge variant={src.variant}>{src.label}</Badge>
                      {evt.retry_count > 0 && (
                        <Badge variant="warning">Retries: {evt.retry_count}</Badge>
                      )}
                    </div>
                    {evt.tool_name && (
                      <p className="font-mono text-[11px] text-text-muted truncate">
                        {evt.tool_name}
                      </p>
                    )}
                    {summaryText && (
                      <p
                        className={cn(
                          'text-[12px]',
                          evt.status === 'FAILED' ? 'text-critical' : 'text-text-secondary',
                        )}
                      >
                        {summaryText}
                      </p>
                    )}
                  </div>
                  <span className="shrink-0 font-mono text-[11px] text-text-muted">
                    {formatDuration(evt.duration_ms)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
