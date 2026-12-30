import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  ListFilter,
  Loader2,
  MessageSquareText,
  Network,
  PanelRightOpen,
  RotateCcw,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Drawer } from '@/components/ui/drawer';
import { AgentActivityPanel } from '@/components/agent/AgentActivityPanel';
import { ContractIntelligence } from '@/components/intelligence/ContractIntelligence';
import { PolicySimulatorDrawer } from '@/components/playbook/PolicySimulatorDrawer';
import { AskClauseLensDrawer } from '@/components/review/AskClauseLensDrawer';
import { DocumentViewer, type DocumentViewMode } from '@/components/review/DocumentViewer';
import { ExportMenu } from '@/components/review/ExportMenu';
import { FindingInspector } from '@/components/review/FindingInspector';
import { FindingsNavigator } from '@/components/review/FindingsNavigator';
import { ProcessingView } from '@/components/review/ProcessingView';
import {
  createReview,
  extractApiErrorInfo,
  fetchReview,
  fetchReviewPreview,
  fetchReviewTrace,
  submitFindingDecision,
} from '@/services/api';
import type {
  ExecutionEvent,
  HumanDecisionPayload,
  ReviewPreviewResponse,
  ReviewResult,
} from '@/types/api';
import { cn } from '@/utils/cn';

interface ReviewWorkspacePageProps {
  onSetContextualActions: (node: React.ReactNode) => void;
  onRefreshHealth: () => void;
}

const TERMINAL_STATUSES = new Set(['COMPLETED', 'PARTIAL', 'FAILED']);

export function ReviewWorkspacePage({
  onSetContextualActions,
  onRefreshHealth,
}: ReviewWorkspacePageProps) {
  const { reviewId } = useParams<{ reviewId: string }>();
  const navigate = useNavigate();

  const [review, setReview] = useState<ReviewResult | null>(null);
  const [trace, setTrace] = useState<ExecutionEvent[]>([]);
  const [preview, setPreview] = useState<ReviewPreviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    kind: 'expired' | 'offline' | 'timeout' | 'error';
    message: string;
  } | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null);
  const [jumpToken, setJumpToken] = useState(0);
  const [workspaceTab, setWorkspaceTab] = useState<
    'review' | 'intelligence' | 'revised' | 'activity'
  >('review');
  const [docMode, setDocMode] = useState<DocumentViewMode>('original');

  const [activityOpen, setActivityOpen] = useState(false);
  const [simOpen, setSimOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [mobileInspectorOpen, setMobileInspectorOpen] = useState(false);

  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [retryingReview, setRetryingReview] = useState(false);
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  const pollTimerRef = useRef<number | null>(null);
  const healthRef = useRef(onRefreshHealth);
  const healthSyncedForReviewRef = useRef<string | null>(null);
  healthRef.current = onRefreshHealth;

  const showToast = useCallback((kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text });
    window.setTimeout(() => setToast((cur) => (cur?.text === text ? null : cur)), 3800);
  }, []);

  // Essential review fetch first; trace & preview are non-blocking so verified findings always render.
  const refreshAllData = useCallback(async (id: string, signal?: AbortSignal) => {
    const revData = await fetchReview(id, signal);
    if (signal?.aborted) return revData;
    setReview(revData);

    // Fetch trace non-blockingly.
    fetchReviewTrace(id, signal)
      .then((traceData) => {
        if (!signal?.aborted) setTrace(traceData);
      })
      .catch(() => {
        // Non-essential trace error must not block verified review findings.
      });

    if (TERMINAL_STATUSES.has(revData.status)) {
      fetchReviewPreview(id, signal)
        .then((prevData) => {
          if (!signal?.aborted) setPreview(prevData);
        })
        .catch(() => {
          // Non-essential preview error must not block verified review findings.
        });

      // Refresh backend health badge ONCE per completed review to avoid render loops.
      if (healthSyncedForReviewRef.current !== `${id}:${revData.status}`) {
        healthSyncedForReviewRef.current = `${id}:${revData.status}`;
        healthRef.current();
      }
    }
    return revData;
  }, []);

  // Initial fetch + polling strictly tied to reviewId (StrictMode & AbortController safe).
  useEffect(() => {
    if (!reviewId) return;
    let cancelled = false;
    const controller = new AbortController();

    const stopPolling = () => {
      if (pollTimerRef.current !== null) {
        window.clearTimeout(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };

    const poll = async (isInitial: boolean) => {
      try {
        const revData = await refreshAllData(reviewId, controller.signal);
        if (cancelled || controller.signal.aborted) return;
        setErrorState(null);
        if (isInitial) setLoading(false);

        if (revData.findings.length > 0) {
          setSelectedFindingId((cur) => cur || revData.findings[0].id);
        }

        if (!TERMINAL_STATUSES.has(revData.status)) {
          pollTimerRef.current = window.setTimeout(() => void poll(false), 1700);
        }
      } catch (err) {
        if (cancelled || controller.signal.aborted) return;
        const info = extractApiErrorInfo(err);
        if (info.code === 'CANCELLED') return;

        if (info.status === 404) {
          setErrorState({
            kind: 'expired',
            message: 'This review session has expired. Start a new review to continue.',
          });
        } else if (info.code === 'TIMEOUT') {
          setErrorState({
            kind: 'timeout',
            message: 'The server is taking longer than expected.',
          });
        } else if (info.code === 'NETWORK_ERROR' || info.code === 'SERVICE_UNAVAILABLE') {
          setErrorState({
            kind: 'offline',
            message: 'Unable to connect to the review server.',
          });
        } else {
          setErrorState({
            kind: 'error',
            message: info.message || 'Unable to load review.',
          });
        }
        setLoading(false);
      }
    };

    setLoading(true);
    setErrorState(null);
    void poll(true);

    return () => {
      cancelled = true;
      controller.abort();
      stopPolling();
    };
  }, [reviewId, reloadNonce, refreshAllData]);

  // Sync top-bar contextual actions cleanly.
  useEffect(() => {
    if (!review || !TERMINAL_STATUSES.has(review.status) || review.status === 'FAILED') {
      onSetContextualActions(null);
      return;
    }
    onSetContextualActions(
      <div className="flex items-center gap-1.5">
        <Button variant="subtle" size="sm" onClick={() => setChatOpen(true)}>
          <MessageSquareText className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">Ask ClauseLens</span>
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setActivityOpen(true)}>
          <Activity className="h-3.5 w-3.5" />
          <span className="hidden md:inline">Agent Activity</span>
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setSimOpen(true)}>
          <FlaskConical className="h-3.5 w-3.5" />
          <span className="hidden md:inline">Policy Simulator</span>
        </Button>
        <ExportMenu
          reviewId={review.review_id}
          onError={(msg) => showToast('err', msg)}
          onSuccess={(msg) => showToast('ok', msg)}
        />
      </div>,
    );
    return () => onSetContextualActions(null);
  }, [review, onSetContextualActions, showToast]);

  const selectedFinding = useMemo(
    () => review?.findings.find((f) => f.id === selectedFindingId) || null,
    [review, selectedFindingId],
  );

  const selectedRule = useMemo(() => {
    if (!selectedFinding?.rule_id || !review?.playbook_snapshot) return null;
    return (
      review.playbook_snapshot.rules.find(
        (r) => r.id.toUpperCase() === selectedFinding.rule_id?.toUpperCase(),
      ) || null
    );
  }, [review, selectedFinding]);

  const handleSelectFinding = (id: string) => {
    setSelectedFindingId(id);
    setActionError(null);
    setJumpToken((t) => t + 1);
    setMobileNavOpen(false);
    if (workspaceTab === 'review' && window.innerWidth < 1024) {
      setMobileInspectorOpen(true);
    }
  };

  const handleSelectFindingFromIntelligence = (id: string) => {
    setSelectedFindingId(id);
    setActionError(null);
    setWorkspaceTab('review');
    setDocMode('original');
    setJumpToken((t) => t + 1);
  };

  const handleStepFinding = (delta: number) => {
    if (!review || review.findings.length === 0) return;
    const idx = review.findings.findIndex((f) => f.id === selectedFindingId);
    const nextIdx =
      idx < 0
        ? 0
        : (idx + delta + review.findings.length) % review.findings.length;
    handleSelectFinding(review.findings[nextIdx].id);
  };

  const handleDecision = async (payload: HumanDecisionPayload): Promise<boolean> => {
    if (!review || !selectedFinding) return false;
    setActionBusy(true);
    setActionError(null);
    try {
      await submitFindingDecision(review.review_id, selectedFinding.id, payload);
      await refreshAllData(review.review_id);
      showToast('ok', `${selectedFinding.id} updated (${payload.action}).`);
      return true;
    } catch (err) {
      const info = extractApiErrorInfo(err);
      setActionError(
        info.status === 409
          ? `${info.message}`
          : info.message,
      );
      return false;
    } finally {
      setActionBusy(false);
    }
  };

  // User-initiated, bounded fresh-review retry preserving the existing partial review.
  const handleRetryAsNewReview = async () => {
    if (!review || retryingReview) return;
    if (!review.original_text || !review.original_text.trim()) {
      navigate('/');
      return;
    }
    setRetryingReview(true);
    try {
      const accepted = await createReview({
        contract_text: review.original_text,
        playbook: review.playbook_snapshot || undefined,
      });
      navigate(`/review/${accepted.review_id}`);
    } catch (err) {
      const info = extractApiErrorInfo(err);
      showToast('err', `Could not start retry review: ${info.message}`);
    } finally {
      setRetryingReview(false);
    }
  };

  if (loading) {
    return (
      <div className="flex flex-1 items-center justify-center gap-2 py-24 text-[13px] text-text-muted">
        <Loader2 className="h-4 w-4 animate-spin text-primary" />
        Loading review session...
      </div>
    );
  }

  if (errorState?.kind === 'expired') {
    return (
      <div className="mx-auto my-16 max-w-md rounded-lg border border-border bg-surface p-7 text-center shadow-sm space-y-3">
        <AlertCircle className="mx-auto h-7 w-7 text-warning" />
        <h1 className="text-[16px] font-semibold text-foreground">Review session expired</h1>
        <p className="text-[13px] text-text-secondary">
          {errorState.message}
        </p>
        <p className="font-mono text-[11px] text-text-muted">{reviewId}</p>
        <div className="flex items-center justify-center gap-2 pt-2">
          <Link to="/">
            <Button>Start New Review</Button>
          </Link>
          <Link to="/">
            <Button variant="secondary">Load Sample Agreement</Button>
          </Link>
        </div>
      </div>
    );
  }

  if (errorState?.kind === 'offline' || errorState?.kind === 'timeout') {
    return (
      <div className="mx-auto my-16 max-w-md rounded-lg border border-border bg-surface p-7 text-center shadow-sm space-y-3">
        <AlertCircle className="mx-auto h-7 w-7 text-critical" />
        <h1 className="text-[16px] font-semibold text-foreground">
          {errorState.kind === 'timeout' ? 'Request timed out' : 'Server unreachable'}
        </h1>
        <p className="text-[13px] text-text-secondary">{errorState.message}</p>
        <div className="flex items-center justify-center gap-2 pt-2">
          <Button onClick={() => setReloadNonce((n) => n + 1)}>Retry</Button>
          <Link to="/">
            <Button variant="secondary">New Review</Button>
          </Link>
        </div>
      </div>
    );
  }

  if (errorState || !review) {
    return (
      <div className="mx-auto my-16 max-w-md rounded-lg border border-red-200 bg-red-50 p-6 text-center space-y-3">
        <AlertCircle className="mx-auto h-6 w-6 text-critical" />
        <p className="text-[13px] font-medium text-[#B91C1C]">
          {errorState?.message || 'Unable to load review.'}
        </p>
        <div className="flex items-center justify-center gap-2">
          <Button size="sm" onClick={() => setReloadNonce((n) => n + 1)}>Retry</Button>
          <Link to="/">
            <Button variant="secondary" size="sm">New Review</Button>
          </Link>
        </div>
      </div>
    );
  }

  if (review.status === 'CREATED' || review.status === 'PROCESSING' || review.status === 'FAILED') {
    return (
      <ProcessingView
        review={review}
        trace={trace}
        onRetry={() => navigate('/')}
      />
    );
  }

  const docTitle = String(review.contract_metadata?.title || 'Contract Agreement');
  const openFindingsCount = review.findings.filter(
    (f) => f.finding_status !== 'COMPLIANT' && f.human_decision !== 'ACCEPTED' && f.human_decision !== 'REJECTED',
  ).length;
  const activeTabDocMode: DocumentViewMode =
    workspaceTab === 'revised' ? 'revised' : docMode;

  return (
    <div className="flex h-[calc(100vh-52px)] flex-col overflow-hidden">
      {/* Compact Review Header + Summary Strip */}
      <div className="glass-surface shrink-0 border-b px-4 py-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <h1 className="text-[14.5px] font-semibold text-foreground truncate max-w-[320px] sm:max-w-[460px]">
              {docTitle}
            </h1>
            <Badge
              variant={review.status === 'COMPLETED' ? 'success' : 'warning'}
            >
              {review.status}
            </Badge>
            <span className="hidden xl:inline font-mono text-[11px] text-text-muted">
              {review.review_id}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[12px]">
            <div className="hidden md:flex items-center gap-3 text-text-secondary">
              <span>
                Coverage{' '}
                <strong className="font-mono text-foreground">
                  {review.summary.fully_evaluated_rules}/{review.summary.total_active_rules}
                </strong>
              </span>
              <span>
                Open{' '}
                <strong className="font-mono text-foreground">{openFindingsCount}</strong>
              </span>
              <span>
                Verified suggestions{' '}
                <strong className="font-mono text-success">
                  {review.summary.auto_suggested_count ?? 0}
                </strong>
              </span>
              <span>
                Needs review{' '}
                <strong className="font-mono text-warning">
                  {(review.summary.needs_review_count ?? 0) + (review.summary.clarification_needed_count ?? 0)}
                </strong>
              </span>
              <span>
                Escalations{' '}
                <strong className="font-mono text-critical">
                  {review.summary.mandatory_escalations}
                </strong>
              </span>
              <span>
                Accepted{' '}
                <strong className="font-mono text-success">
                  {review.summary.accepted_suggestions}
                </strong>
              </span>
            </div>

            <div className="inline-flex rounded-lg border border-border bg-slate-100/80 p-0.5">
              {([
                { id: 'review', label: 'Review' },
                { id: 'intelligence', label: 'Intelligence', icon: true },
                { id: 'revised', label: 'Revised document' },
                { id: 'activity', label: 'Activity' },
              ] as const).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => {
                    setWorkspaceTab(t.id);
                    if (t.id === 'review' && docMode === 'revised') setDocMode('original');
                  }}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-[4px] px-2 py-0.5 text-[11.5px] font-medium transition-colors',
                    workspaceTab === t.id
                      ? 'bg-surface text-foreground shadow-sm'
                      : 'text-text-secondary hover:text-foreground',
                  )}
                >
                  {'icon' in t && t.icon ? <Network className="h-3 w-3" /> : null}
                  {t.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Partial / incomplete review banner */}
        {(review.status === 'PARTIAL' ||
          (review.policy_coverage &&
            (review.policy_coverage.unevaluated_rules.length > 0 ||
              review.policy_coverage.partially_evaluated_rules.length > 0))) && (() => {
          const incompleteRuleIds = [
            ...(review.policy_coverage?.partially_evaluated_rules || []),
            ...(review.policy_coverage?.unevaluated_rules || []),
          ];
          const verifiedFindingsCount = review.findings.filter(
            (f) => f.finding_status !== 'INCOMPLETE',
          ).length;
          return (
            <div className="mt-2 flex flex-wrap items-start justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] text-[#92400E]">
              <div className="flex items-start gap-2 min-w-0">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <div className="space-y-0.5">
                  <p className="font-medium">
                    Partial review available. Some AI analysis could not be completed. Verified findings have been preserved.
                  </p>
                  <p className="text-[11.5px] text-[#92400E]/90">
                    Completed checks:{' '}
                    <strong className="font-mono">
                      {review.summary.fully_evaluated_rules}/{review.summary.total_active_rules}
                    </strong>
                    {' · '}
                    Verified findings:{' '}
                    <strong className="font-mono">{verifiedFindingsCount}</strong>
                    {' · '}
                    Incomplete policies:{' '}
                    <strong className="font-mono">
                      {incompleteRuleIds.length > 0 ? incompleteRuleIds.join(', ') : 'none'}
                    </strong>
                    {review.failed_stage ? (
                      <>
                        {' · '}
                        Failed stage:{' '}
                        <strong className="font-mono">{review.failed_stage}</strong>
                      </>
                    ) : null}
                  </p>
                  {review.processing_errors.length > 0 && (
                    <p className="font-mono text-[11px] text-[#92400E]/80 truncate max-w-[780px]">
                      {review.processing_errors[review.processing_errors.length - 1]}
                    </p>
                  )}
                </div>
              </div>
              <Button
                variant="secondary"
                size="xs"
                disabled={retryingReview}
                onClick={() => void handleRetryAsNewReview()}
                className="shrink-0 border-amber-300 bg-white text-[#92400E] hover:bg-amber-100"
              >
                <RotateCcw className={cn('h-3 w-3', retryingReview && 'animate-spin')} />
                {retryingReview ? 'Starting...' : 'Retry as new review'}
              </Button>
            </div>
          );
        })()}

        {/* Mobile panel triggers */}
        {workspaceTab !== 'activity' && workspaceTab !== 'intelligence' && (
          <div className="mt-2 flex items-center gap-2 lg:hidden">
            <Button variant="secondary" size="xs" onClick={() => setMobileNavOpen(true)}>
              <ListFilter className="h-3.5 w-3.5" />
              Findings ({review.findings.length})
            </Button>
            <Button variant="secondary" size="xs" onClick={() => setMobileInspectorOpen(true)}>
              <PanelRightOpen className="h-3.5 w-3.5" />
              Inspector
            </Button>
          </div>
        )}
      </div>

      {/* Main Content Area */}
      {workspaceTab === 'intelligence' ? (
        <ContractIntelligence
          review={review}
          preview={preview}
          onSelectFinding={handleSelectFindingFromIntelligence}
        />
      ) : workspaceTab === 'activity' ? (
        <div className="flex-1 overflow-y-auto pane-scroll bg-background">
          <div className="mx-auto max-w-4xl">
            <div className="mt-4 rounded-lg border border-border bg-surface shadow-sm">
              <div className="border-b border-border px-5 py-3.5">
                <h2 className="text-[14.5px] font-semibold text-foreground">
                  Agent Execution Trace
                </h2>
                <p className="text-[12px] text-text-muted">
                  Real observable tool calls, validation gates, and Gemini token usage.
                </p>
              </div>
              <AgentActivityPanel
                trace={trace}
                usage={review.usage_metadata}
                totalDurationMs={review.total_duration_ms}
              />
            </div>
          </div>
        </div>
      ) : (
        <div className="grid flex-1 min-h-0 grid-cols-1 lg:grid-cols-[276px_minmax(0,1fr)_372px]">
          {/* Left Panel (Desktop) */}
          <div className="hidden lg:block min-h-0">
            <FindingsNavigator
              findings={review.findings}
              coverage={review.policy_coverage}
              selectedId={selectedFindingId}
              onSelect={handleSelectFinding}
            />
          </div>

          {/* Center Panel */}
          <div className="min-h-0 min-w-0">
            <DocumentViewer
              title={docTitle}
              originalText={review.original_text || ''}
              preview={preview}
              findings={review.findings}
              selectedFindingId={selectedFindingId}
              mode={activeTabDocMode}
              onModeChange={(m) => {
                setDocMode(m);
                setWorkspaceTab(m === 'revised' ? 'revised' : 'review');
              }}
              onSelectFinding={handleSelectFinding}
              onPrevFinding={() => handleStepFinding(-1)}
              onNextFinding={() => handleStepFinding(1)}
              jumpToken={jumpToken}
            />
          </div>

          {/* Right Panel (Desktop) */}
          <div className="hidden lg:block min-h-0">
            <FindingInspector
              finding={selectedFinding}
              rule={selectedRule}
              documentHash={review.document_hash}
              busy={actionBusy}
              actionError={actionError}
              onAction={handleDecision}
              onJumpToSource={() => {
                setWorkspaceTab('review');
                setDocMode('original');
                setJumpToken((t) => t + 1);
              }}
            />
          </div>
        </div>
      )}

      {/* Drawers */}
      <Drawer
        open={activityOpen}
        onClose={() => setActivityOpen(false)}
        title="Agent Activity"
        subtitle="Observable multi-step Gemini tool calls & deterministic validators"
        widthClass="max-w-[560px]"
      >
        <AgentActivityPanel
          trace={trace}
          usage={review.usage_metadata}
          totalDurationMs={review.total_duration_ms}
        />
      </Drawer>

      <Drawer
        open={simOpen}
        onClose={() => setSimOpen(false)}
        title="Policy Simulator"
        subtitle="Deterministic what-if analysis (zero Gemini calls)"
        widthClass="max-w-[460px]"
      >
        <PolicySimulatorDrawer
          reviewId={review.review_id}
          playbook={review.playbook_snapshot}
        />
      </Drawer>

      <AskClauseLensDrawer
        open={chatOpen}
        onClose={() => setChatOpen(false)}
        reviewId={review.review_id}
        onSelectCitation={(citation) => {
          const targetId =
            citation.finding_id ||
            (citation.clause_id
              ? review.findings.find((f) => f.clause_id === citation.clause_id)?.id
              : undefined);
          if (targetId) {
            handleSelectFindingFromIntelligence(targetId);
            setChatOpen(false);
          }
        }}
      />

      <Drawer
        open={mobileNavOpen}
        onClose={() => setMobileNavOpen(false)}
        title="Findings"
        side="left"
        widthClass="max-w-[320px]"
      >
        <FindingsNavigator
          findings={review.findings}
          coverage={review.policy_coverage}
          selectedId={selectedFindingId}
          onSelect={handleSelectFinding}
        />
      </Drawer>

      <Drawer
        open={mobileInspectorOpen}
        onClose={() => setMobileInspectorOpen(false)}
        title={selectedFinding?.id || 'Inspector'}
        side="right"
        widthClass="max-w-[420px]"
      >
        <FindingInspector
          finding={selectedFinding}
          rule={selectedRule}
          documentHash={review.document_hash}
          busy={actionBusy}
          actionError={actionError}
          onAction={handleDecision}
          onJumpToSource={() => {
            setMobileInspectorOpen(false);
            setWorkspaceTab('review');
            setDocMode('original');
            setJumpToken((t) => t + 1);
          }}
        />
      </Drawer>

      {/* Lightweight Toast */}
      {toast && (
        <div
          role="status"
          className={cn(
            'fixed bottom-4 left-1/2 z-50 -translate-x-1/2 flex items-center gap-2 rounded-md border px-3.5 py-2 text-[12.5px] font-medium shadow-lg',
            toast.kind === 'ok'
              ? 'border-emerald-200 bg-surface text-[#047857]'
              : 'border-red-200 bg-red-50 text-[#B91C1C]',
          )}
        >
          {toast.kind === 'ok' ? (
            <CheckCircle2 className="h-4 w-4" />
          ) : (
            <AlertCircle className="h-4 w-4" />
          )}
          {toast.text}
        </div>
      )}
    </div>
  );
}
