import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Edit3,
  Loader2,
  RotateCcw,
  ShieldAlert,
  X,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { WordDiff } from './WordDiff';
import type {
  Finding,
  HumanDecisionPayload,
  PlaybookRule,
} from '@/types/api';
import { humanizeLabel } from '@/utils/format';
import { cn } from '@/utils/cn';

interface FindingInspectorProps {
  finding: Finding | null;
  rule: PlaybookRule | null;
  documentHash?: string | null;
  busy: boolean;
  actionError: string | null;
  onAction: (payload: HumanDecisionPayload) => Promise<boolean>;
  onJumpToSource: () => void;
}

function severityVariant(sev: string): 'critical' | 'high' | 'warning' | 'info' | 'neutral' {
  if (sev === 'CRITICAL') return 'critical';
  if (sev === 'HIGH') return 'high';
  if (sev === 'MEDIUM') return 'warning';
  if (sev === 'LOW') return 'info';
  return 'neutral';
}

function replacementBadge(status: string): { label: string; variant: 'success' | 'warning' | 'critical' | 'neutral' } {
  switch (status) {
    case 'VERIFIED':
      return { label: 'Verified', variant: 'success' };
    case 'REQUIRES_REVIEW':
      return { label: 'Requires review', variant: 'warning' };
    case 'INVALID':
      return { label: 'Invalid', variant: 'critical' };
    default:
      return { label: 'Not available', variant: 'neutral' };
  }
}

const CHECK_LABELS: Record<string, string> = {
  source_verified: 'Source evidence verified',
  policy_identified: 'Applicable policy identified',
  party_scope_verified: 'Party scope established',
  values_verified: 'Values verified (no conflict)',
  units_compatible: 'Units compatible',
  conflicting_evidence: 'No conflicting evidence',
  replacement_validated: 'Replacement validated',
  mandatory_escalation: 'Mandatory escalation required',
  explicit_playbook_escalation: 'Explicit playbook escalation policy',
  safety_escalation: 'Safety-based escalation triggered',
};

export function FindingInspector({
  finding,
  rule,
  documentHash,
  busy,
  actionError,
  onAction,
  onJumpToSource,
}: FindingInspectorProps) {
  const [whyOpen, setWhyOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState('');
  const [editNotes, setEditNotes] = useState('');
  const [overrideOpen, setOverrideOpen] = useState(false);
  const [overrideNotes, setOverrideNotes] = useState('');
  const [overrideConfirmed, setOverrideConfirmed] = useState(false);

  useEffect(() => {
    setEditing(false);
    setOverrideOpen(false);
    setOverrideConfirmed(false);
    setOverrideNotes('');
    setEditText(finding?.suggested_replacement || '');
    setEditNotes(finding?.reviewer_notes || '');
  }, [finding?.id]);

  if (!finding) {
    return (
      <div className="flex h-full flex-col items-center justify-center border-l border-border bg-surface p-6 text-center text-[13px] text-text-muted">
        Select a finding from the list or click highlighted contract text to inspect evidence and take action.
      </div>
    );
  }

  const repBadge = replacementBadge(finding.replacement_validation_status);
  const hasReplacement = Boolean(finding.suggested_replacement?.trim());
  const isInvalidReplacement = finding.replacement_validation_status === 'INVALID';
  const hasNumericEval = Boolean(finding.numeric_evaluation);
  const isExplicitEsc =
    finding.escalation_source === 'PLAYBOOK_POLICY' ||
    finding.escalation_source === 'PLAYBOOK_AND_SAFETY' ||
    Boolean(finding.verification_checks?.explicit_playbook_escalation);
  const isSafetyEsc =
    finding.escalation_source === 'SAFETY_CHECK' ||
    finding.escalation_source === 'PLAYBOOK_AND_SAFETY' ||
    Boolean(finding.verification_checks?.safety_escalation);

  const categoryBadge: { label: string; variant: 'success' | 'warning' | 'critical' | 'info' | 'neutral' } =
    finding.decision_category === 'AUTO_SUGGEST'
      ? { label: 'Auto-suggested', variant: 'success' }
      : finding.decision_category === 'MANDATORY_ESCALATION'
        ? { label: 'Escalation required', variant: 'critical' }
        : finding.decision_category === 'REQUEST_CLARIFICATION'
          ? { label: 'Clarification needed', variant: 'info' }
          : finding.decision_category === 'COMPLIANT'
            ? { label: 'Compliant', variant: 'success' }
            : { label: 'Needs review', variant: 'warning' };

  const canAcceptDirectly =
    hasReplacement &&
    !isInvalidReplacement &&
    !finding.mandatory_escalation &&
    finding.human_decision !== 'ACCEPTED';

  const handleSaveEdit = async () => {
    const ok = await onAction({
      action: 'EDIT',
      replacement_text: editText,
      reviewer_notes: editNotes || undefined,
      document_hash: documentHash || undefined,
    });
    if (ok) setEditing(false);
  };

  const handleOverrideAccept = async () => {
    if (!overrideConfirmed || !overrideNotes.trim()) return;
    const ok = await onAction({
      action: 'ACCEPT',
      confirm_escalation_override: true,
      reviewer_notes: overrideNotes.trim(),
      document_hash: documentHash || undefined,
    });
    if (ok) {
      setOverrideOpen(false);
      setOverrideConfirmed(false);
      setOverrideNotes('');
    }
  };

  return (
    <div className="flex h-full flex-col border-l border-border bg-surface">
      <div className="flex-1 overflow-y-auto pane-scroll p-4 space-y-5">
        {/* A. Finding Header */}
        <section className="space-y-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant={categoryBadge.variant}>{categoryBadge.label}</Badge>
            <Badge variant={severityVariant(finding.severity)}>{finding.severity}</Badge>
            <span className="font-mono text-[10.5px] text-text-muted ml-auto">
              {finding.id}
              {finding.section_number ? ` · Sec ${finding.section_number}` : ''}
            </span>
          </div>
          <h2 className="text-[15px] font-semibold leading-snug text-foreground">
            {finding.title}
          </h2>
          <p className="text-[12px] text-text-secondary">
            {finding.category}
            {finding.affected_party ? ` · Party: ${finding.affected_party}` : ''}
          </p>
        </section>

        {/* Honest Escalation / Status Banner */}
        {finding.mandatory_escalation && finding.human_decision !== 'ACCEPTED' && (
          <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-[12px] text-[#991B1B] space-y-1">
            <div className="flex items-center gap-1.5 font-semibold">
              <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              Escalation required
            </div>
            <p className="text-[11.5px] leading-relaxed">
              {isExplicitEsc && isSafetyEsc
                ? 'Required by explicit company playbook policy and an independent safety check.'
                : isExplicitEsc
                  ? 'Required by explicit company playbook escalation policy.'
                  : 'Triggered by an independent safety verification check (not an explicit playbook escalation rule).'}
            </p>
          </div>
        )}

        {!finding.mandatory_escalation &&
          finding.decision_category === 'REQUEST_CLARIFICATION' &&
          finding.human_decision !== 'ACCEPTED' && (
            <div className="rounded-md border border-blue-200 bg-blue-50 px-3 py-2.5 text-[12px] text-[#1D4ED8] space-y-1">
              <div className="font-semibold">Clarification needed</div>
              <p className="text-[11.5px] leading-relaxed">
                {finding.unresolved_questions[0] ||
                  'Required business parameters are absent from the active playbook.'}
              </p>
            </div>
          )}

        {finding.human_decision === 'ACCEPTED' && (
          <div className="flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-[12px] text-[#047857]">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>
              Accepted{finding.post_edit_resolved ? ' — constraint verified resolved.' : ' — pending substantive legal sign-off.'}
            </span>
          </div>
        )}

        {/* B. Suggested Redline (elevated near top for fast reviewer scanning) */}
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">
              Suggested Redline
            </h3>
            <Badge variant={repBadge.variant}>{repBadge.label}</Badge>
          </div>

          {editing ? (
            <div className="space-y-2 rounded-md border border-border bg-background p-3">
              <textarea
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
                rows={4}
                className="w-full rounded-[6px] border border-border-strong bg-surface p-2 font-serif text-[12.5px] text-foreground focus:border-primary focus:outline-none"
                placeholder="Enter revised contract language..."
              />
              <input
                type="text"
                value={editNotes}
                onChange={(e) => setEditNotes(e.target.value)}
                placeholder="Reviewer note (optional)"
                className="h-8 w-full rounded-[6px] border border-border bg-surface px-2.5 text-[12px] text-foreground focus:border-primary focus:outline-none"
              />
              <div className="flex items-center gap-2">
                <Button size="xs" onClick={() => void handleSaveEdit()} disabled={busy || !editText.trim()}>
                  {busy && <Loader2 className="h-3 w-3 animate-spin" />}
                  Save &amp; Validate
                </Button>
                <Button variant="ghost" size="xs" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
              </div>
              <p className="text-[11px] text-text-muted">
                Saved edits remain pending explicit acceptance and preserve the original AI suggestion.
              </p>
            </div>
          ) : hasReplacement && finding.suggested_replacement ? (
            <div className="space-y-2 rounded-md border border-border bg-background/60 p-3 font-serif text-[12.5px]">
              <WordDiff
                original={finding.replacement_target || finding.source_quote || ''}
                proposed={finding.suggested_replacement}
              />
              {finding.redline_validation?.remaining_issues?.length ? (
                <ul className="mt-2 list-disc pl-4 font-sans text-[11px] text-[#B45309] space-y-0.5">
                  {finding.redline_validation.remaining_issues.map((iss, i) => (
                    <li key={i}>{iss}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : (
            <p className="rounded-md border border-dashed border-border bg-background px-3 py-2 text-[12px] text-text-muted">
              No replacement language generated. Human input required before drafting changes.
            </p>
          )}
        </section>

        {/* C. Explanation */}
        <section className="space-y-1.5">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">
            Explanation
          </h3>
          <p className="text-[12.5px] leading-relaxed text-text-secondary">
            {finding.explanation}
          </p>
        </section>

        {/* D. Original Evidence */}
        <section className="space-y-1.5">
          <div className="flex items-center justify-between">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">
              Original Evidence
            </h3>
            {finding.evidence_verified && (
              <button
                type="button"
                onClick={onJumpToSource}
                className="inline-flex items-center gap-0.5 text-[11.5px] font-medium text-primary hover:underline"
              >
                Jump to source
                <ArrowUpRight className="h-3 w-3" />
              </button>
            )}
          </div>
          {finding.finding_status === 'MISSING_CLAUSE' ? (
            <p className="rounded-md border border-dashed border-border bg-background px-3 py-2 text-[12px] text-text-secondary">
              No supporting clause found — this finding identifies an absent required provision.
            </p>
          ) : finding.source_quote ? (
            <blockquote className="rounded-md border border-border bg-background px-3 py-2.5 font-serif text-[12.5px] leading-relaxed text-foreground">
              “{finding.source_quote}”
            </blockquote>
          ) : (
            <p className="text-[12px] text-text-muted">No verbatim source quotation available.</p>
          )}
        </section>

        {/* E. Applicable Policy */}
        <section className="space-y-1.5">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">
            Applicable Policy
          </h3>
          {rule ? (
            <div className="rounded-md border border-border bg-background/70 px-3 py-2.5 space-y-1.5">
              <div className="flex items-center gap-1.5">
                <span className="font-mono text-[11px] font-semibold text-indigo-700 bg-primary-subtle rounded-[4px] px-1.5 py-0.5">
                  {rule.id}
                </span>
                <span className="text-[12px] font-medium text-foreground">{rule.category}</span>
              </div>
              <p className="text-[12px] text-foreground leading-relaxed">
                {rule.original_rule_text}
              </p>
              <p className="text-[11.5px] text-text-muted leading-relaxed">
                {rule.rationale}
              </p>
            </div>
          ) : (
            <p className="rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-[12px] text-[#1D4ED8]">
              Advisory observation — outside the active company playbook. Not counted as a policy violation.
            </p>
          )}
        </section>

        {/* F. Evaluation */}
        <section className="space-y-1.5">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">
            Evaluation
          </h3>
          {hasNumericEval && finding.numeric_evaluation ? (
            <div className="rounded-md border border-border overflow-hidden text-[12px]">
              <div className="grid grid-cols-[120px_1fr] border-b border-border">
                <span className="bg-background px-3 py-1.5 text-text-muted">Contract value</span>
                <span className="px-3 py-1.5 font-mono font-medium text-foreground">
                  {String(finding.numeric_evaluation.actual_value ?? 'Missing')}{' '}
                  {finding.numeric_evaluation.actual_unit || ''}
                </span>
              </div>
              <div className="grid grid-cols-[120px_1fr] border-b border-border">
                <span className="bg-background px-3 py-1.5 text-text-muted">Policy rule</span>
                <span className="px-3 py-1.5 font-mono text-foreground">
                  {finding.numeric_evaluation.operator === 'gte'
                    ? 'At least '
                    : finding.numeric_evaluation.operator === 'lte'
                      ? 'At most '
                      : ''}
                  {String(finding.numeric_evaluation.required_value ?? '—')}{' '}
                  {finding.numeric_evaluation.required_unit || ''}
                </span>
              </div>
              <div className="grid grid-cols-[120px_1fr]">
                <span className="bg-background px-3 py-1.5 text-text-muted">Numeric result</span>
                <span
                  className={cn(
                    'px-3 py-1.5 font-mono font-semibold',
                    finding.numeric_evaluation.comparison_result === 'PASS'
                      ? 'text-success'
                      : 'text-critical',
                  )}
                >
                  {finding.numeric_evaluation.comparison_result}
                </span>
              </div>
            </div>
          ) : (
            <div className="space-y-1 rounded-md border border-border bg-background/50 px-3 py-2 text-[12px]">
              {finding.semantic_outcome && (
                <p>
                  <span className="text-text-muted">Semantic outcome:</span>{' '}
                  <span className="font-mono font-medium text-foreground">
                    {finding.semantic_outcome}
                  </span>
                </p>
              )}
              <p className="text-text-secondary">
                Source: <span className="font-mono text-[11px]">{finding.conclusion_source}</span>
              </p>
            </div>
          )}
        </section>

        {/* G. Why this decision? */}
        <section className="rounded-md border border-border overflow-hidden">
          <button
            type="button"
            onClick={() => setWhyOpen((v) => !v)}
            className="flex w-full items-center justify-between bg-background/60 px-3 py-2 text-[12px] font-medium text-foreground hover:bg-slate-100"
          >
            <span>Why this decision? ({humanizeLabel(finding.confidence_level)} confidence)</span>
            {whyOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </button>

          {whyOpen && (
            <div className="border-t border-border p-3 space-y-3 text-[11.5px]">
              {Object.keys(finding.verification_checks || {}).length > 0 && (
                <ul className="space-y-1">
                  {Object.entries(finding.verification_checks)
                    .filter(([k]) => CHECK_LABELS[k])
                    .map(([key, val]) => {
                      const inverted = key === 'conflicting_evidence';
                      const ok = inverted ? !val : Boolean(val);
                      const isEscFlag =
                        key === 'mandatory_escalation' ||
                        key === 'explicit_playbook_escalation' ||
                        key === 'safety_escalation';
                      return (
                        <li key={key} className="flex items-center gap-2 text-text-secondary">
                          {isEscFlag ? (
                            <AlertTriangle className={cn('h-3.5 w-3.5 shrink-0', val ? 'text-warning' : 'text-slate-300')} />
                          ) : ok ? (
                            <Check className="h-3.5 w-3.5 shrink-0 text-success" />
                          ) : (
                            <X className="h-3.5 w-3.5 shrink-0 text-critical" />
                          )}
                          <span>
                            {CHECK_LABELS[key]}:{' '}
                            <span className="font-mono text-foreground">{val ? 'yes' : 'no'}</span>
                          </span>
                        </li>
                      );
                    })}
                </ul>
              )}

              {finding.confidence_reasons.length > 0 && (
                <div className="space-y-1">
                  <p className="font-semibold text-foreground">Confidence basis</p>
                  <ul className="list-disc pl-4 text-text-secondary space-y-0.5">
                    {finding.confidence_reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </div>
              )}

              {finding.human_review_reasons.length > 0 && (
                <div className="space-y-1">
                  <p className="font-semibold text-foreground">Escalation / review notes</p>
                  <ul className="list-disc pl-4 text-text-secondary space-y-0.5">
                    {finding.human_review_reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </section>

        {/* Explicit Escalation Override Panel */}
        {overrideOpen && (
          <div className="rounded-md border border-amber-300 bg-amber-50 p-3 space-y-2.5 text-[12px]">
            <p className="font-semibold text-[#92400E]">
              Manual escalation override confirmation
            </p>
            <p className="text-[11.5px] text-[#78350F]">
              Prototype reviewer identity is not authenticated. Provide a reason before accepting an escalated finding.
            </p>
            <textarea
              value={overrideNotes}
              onChange={(e) => setOverrideNotes(e.target.value)}
              rows={2}
              placeholder="Justification / approval reference (required)..."
              className="w-full rounded-[6px] border border-amber-300 bg-surface p-2 text-[12px] text-foreground focus:border-primary focus:outline-none"
            />
            <label className="flex items-start gap-2 cursor-pointer text-[11.5px] text-[#78350F]">
              <input
                type="checkbox"
                checked={overrideConfirmed}
                onChange={(e) => setOverrideConfirmed(e.target.checked)}
                className="mt-0.5 accent-[#D97706]"
              />
              <span>I confirm this escalated change has been reviewed and approved for draft inclusion.</span>
            </label>
            <div className="flex items-center gap-2">
              <Button
                size="xs"
                variant="success"
                onClick={() => void handleOverrideAccept()}
                disabled={busy || !overrideConfirmed || !overrideNotes.trim()}
              >
                {busy && <Loader2 className="h-3 w-3 animate-spin" />}
                Confirm override &amp; accept
              </Button>
              <Button size="xs" variant="ghost" onClick={() => setOverrideOpen(false)}>
                Cancel
              </Button>
            </div>
          </div>
        )}

        {actionError && (
          <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12px] text-[#B91C1C]">
            {actionError}
          </div>
        )}
      </div>

      {/* H. Sticky Action Bar */}
      <div className="shrink-0 border-t border-border bg-background/80 p-3 space-y-2">
        <div className="flex flex-wrap gap-1.5">
          {finding.mandatory_escalation && finding.human_decision !== 'ACCEPTED' ? (
            <>
              <Button
                size="sm"
                className="flex-1"
                onClick={() => void onAction({ action: 'ESCALATE', document_hash: documentHash || undefined })}
                disabled={busy || finding.human_decision === 'ESCALATED'}
              >
                <ShieldAlert className="h-3.5 w-3.5" />
                {finding.human_decision === 'ESCALATED' ? 'Escalated' : 'Escalate'}
              </Button>
              {hasReplacement && !isInvalidReplacement && (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => setOverrideOpen((v) => !v)}
                  disabled={busy}
                  title="Accepting an escalated finding requires explicit confirmation"
                >
                  Override &amp; Accept
                </Button>
              )}
            </>
          ) : canAcceptDirectly ? (
            <Button
              size="sm"
              variant="success"
              className="flex-1"
              onClick={() => void onAction({ action: 'ACCEPT', document_hash: documentHash || undefined })}
              disabled={busy}
            >
              <Check className="h-3.5 w-3.5" />
              Accept change
            </Button>
          ) : null}

          <Button
            size="sm"
            variant="secondary"
            onClick={() => void onAction({ action: 'REJECT', document_hash: documentHash || undefined })}
            disabled={busy || finding.human_decision === 'REJECTED'}
          >
            <X className="h-3.5 w-3.5" />
            Reject
          </Button>
        </div>

        <div className="flex items-center justify-between gap-1.5">
          <div className="flex items-center gap-1.5">
            <Button
              size="xs"
              variant="ghost"
              onClick={() => setEditing((v) => !v)}
              disabled={busy}
            >
              <Edit3 className="h-3 w-3" />
              Edit suggestion
            </Button>
            {!finding.mandatory_escalation && finding.human_decision !== 'ESCALATED' && (
              <Button
                size="xs"
                variant="ghost"
                onClick={() => void onAction({ action: 'ESCALATE', document_hash: documentHash || undefined })}
                disabled={busy}
              >
                <ShieldAlert className="h-3 w-3" />
                Escalate
              </Button>
            )}
          </div>
          {finding.human_decision !== 'PENDING' && (
            <Button
              size="xs"
              variant="ghost"
              onClick={() => void onAction({ action: 'RESET', document_hash: documentHash || undefined })}
              disabled={busy}
            >
              <RotateCcw className="h-3 w-3" />
              Reset
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
