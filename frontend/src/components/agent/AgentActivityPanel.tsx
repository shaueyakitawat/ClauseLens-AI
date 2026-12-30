import { useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import type { ExecutionEvent, UsageMetadata } from '@/types/api';
import { formatDuration, humanizeLabel } from '@/utils/format';
import { cn } from '@/utils/cn';

interface AgentActivityPanelProps {
  trace: ExecutionEvent[];
  usage?: UsageMetadata | null;
  totalDurationMs?: number | null;
}

const SOURCE_META: Record<
  string,
  { label: string; variant: 'default' | 'info' | 'neutral' | 'warning' }
> = {
  GEMINI_REQUESTED: { label: 'Model tool call', variant: 'default' },
  ORCHESTRATOR: { label: 'Orchestrator', variant: 'info' },
  DETERMINISTIC_VALIDATOR: { label: 'Validator', variant: 'neutral' },
  FALLBACK: { label: 'Fallback', variant: 'warning' },
};

export function AgentActivityPanel({
  trace,
  usage,
  totalDurationMs,
}: AgentActivityPanelProps) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const toggle = (id: string) =>
    setExpanded((prev) => ({ ...prev, [id]: !prev[id] }));

  return (
    <div className="space-y-5 p-5">
      {/* Top Metrics */}
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
        <div className="rounded-md border border-border bg-background px-3 py-2">
          <p className="text-[10.5px] uppercase tracking-wide text-text-muted">Model</p>
          <p className="mt-0.5 font-mono text-[12px] font-medium text-foreground truncate">
            {usage?.model_name || '—'}
          </p>
        </div>
        <div className="rounded-md border border-border bg-background px-3 py-2">
          <p className="text-[10.5px] uppercase tracking-wide text-text-muted">Duration</p>
          <p className="mt-0.5 font-mono text-[12px] font-medium text-foreground">
            {formatDuration(totalDurationMs)}
          </p>
        </div>
        <div className="rounded-md border border-border bg-background px-3 py-2">
          <p className="text-[10.5px] uppercase tracking-wide text-text-muted">API Requests</p>
          <p className="mt-0.5 font-mono text-[12px] font-medium text-foreground">
            {usage?.api_request_count ?? 0}
          </p>
        </div>
        <div className="rounded-md border border-border bg-background px-3 py-2">
          <p className="text-[10.5px] uppercase tracking-wide text-text-muted">Native Tool Calls</p>
          <p className="mt-0.5 font-mono text-[12px] font-medium text-foreground">
            {usage?.tool_execution_count ?? 0}
          </p>
        </div>
        <div className="rounded-md border border-border bg-background px-3 py-2 col-span-2">
          <p className="text-[10.5px] uppercase tracking-wide text-text-muted">Token Usage</p>
          <p className="mt-0.5 font-mono text-[12px] font-medium text-foreground">
            {usage?.total_tokens != null
              ? `${usage.total_tokens.toLocaleString()} total (${(usage.input_tokens ?? 0).toLocaleString()} in / ${(usage.output_tokens ?? 0).toLocaleString()} out)`
              : 'Not reported'}
          </p>
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-muted">
        <span>Sources:</span>
        <Badge variant="default">Model tool call</Badge>
        <Badge variant="info">Orchestrator</Badge>
        <Badge variant="neutral">Validator</Badge>
        <Badge variant="warning">Fallback</Badge>
      </div>

      {/* Timeline */}
      {trace.length === 0 ? (
        <div className="rounded-md border border-dashed border-border p-8 text-center text-[12.5px] text-text-muted">
          No trace events recorded yet.
        </div>
      ) : (
        <ol className="relative space-y-2 border-l border-border pl-4 ml-2">
          {trace.map((evt) => {
            const open = Boolean(expanded[evt.id]);
            const src = SOURCE_META[evt.execution_source] || {
              label: evt.execution_source,
              variant: 'neutral' as const,
            };
            const hasDetails =
              Object.keys(evt.safe_input_summary || {}).length > 0 ||
              Object.keys(evt.safe_output_summary || {}).length > 0 ||
              Boolean(evt.error_message);
            const summaryLine =
              typeof evt.safe_output_summary?.summary === 'string'
                ? evt.safe_output_summary.summary
                : evt.error_message || null;

            return (
              <li key={evt.id} className="relative">
                <span
                  className={cn(
                    'absolute -left-[22px] top-3 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-surface',
                  )}
                >
                  {evt.status === 'SUCCESS' ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-success" />
                  ) : evt.status === 'FAILED' ? (
                    <AlertCircle className="h-3.5 w-3.5 text-critical" />
                  ) : (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
                  )}
                </span>

                <div className="rounded-md border border-border bg-surface overflow-hidden">
                  <button
                    type="button"
                    onClick={() => hasDetails && toggle(evt.id)}
                    className={cn(
                      'flex w-full items-start justify-between gap-2 px-3 py-2.5 text-left',
                      hasDetails && 'hover:bg-slate-50',
                    )}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-[10.5px] text-text-muted">
                          #{String(evt.sequence_number).padStart(2, '0')}
                        </span>
                        <span className="text-[12.5px] font-medium text-foreground">
                          {humanizeLabel(evt.step_name.replace(/^tool:/, ''))}
                        </span>
                        <Badge variant={src.variant} className="text-[10px] px-1.5 py-0">
                          {src.label}
                        </Badge>
                        {evt.retry_count > 0 && (
                          <Badge variant="warning" className="text-[10px] px-1.5 py-0">
                            {evt.retry_count} retry
                          </Badge>
                        )}
                      </div>
                      {evt.tool_name && (
                        <p className="font-mono text-[11px] text-text-muted truncate">
                          {evt.tool_name}
                        </p>
                      )}
                      {summaryLine && (
                        <p
                          className={cn(
                            'text-[11.5px]',
                            evt.status === 'FAILED' ? 'text-critical' : 'text-text-secondary',
                          )}
                        >
                          {summaryLine}
                        </p>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className="font-mono text-[11px] text-text-muted">
                        {formatDuration(evt.duration_ms)}
                      </span>
                      {hasDetails && (
                        open ? (
                          <ChevronDown className="h-3.5 w-3.5 text-text-muted" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 text-text-muted" />
                        )
                      )}
                    </div>
                  </button>

                  {open && hasDetails && (
                    <div className="border-t border-border bg-background/70 px-3 py-2.5 space-y-2 text-[11px]">
                      {evt.error_message && (
                        <div>
                          <p className="font-semibold text-critical mb-0.5">Error</p>
                          <pre className="whitespace-pre-wrap font-mono text-[#B91C1C]">
                            {evt.error_message}
                          </pre>
                        </div>
                      )}
                      {Object.keys(evt.safe_input_summary || {}).length > 0 && (
                        <div>
                          <p className="font-semibold text-text-secondary mb-0.5">Input summary</p>
                          <pre className="max-h-32 overflow-auto rounded bg-surface border border-border p-2 font-mono text-[10.5px] text-foreground">
                            {JSON.stringify(evt.safe_input_summary, null, 2)}
                          </pre>
                        </div>
                      )}
                      {Object.keys(evt.safe_output_summary || {}).length > 0 && (
                        <div>
                          <p className="font-semibold text-text-secondary mb-0.5">Output summary</p>
                          <pre className="max-h-32 overflow-auto rounded bg-surface border border-border p-2 font-mono text-[10.5px] text-foreground">
                            {JSON.stringify(evt.safe_output_summary, null, 2)}
                          </pre>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
