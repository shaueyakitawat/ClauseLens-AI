import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Play,
  RotateCcw,
  Save,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { extractApiError, validatePlaybook } from '@/services/api';
import type { Playbook, PlaybookValidationResponse } from '@/types/api';
import {
  clearSessionPlaybook,
  loadSessionPlaybook,
  saveSessionPlaybook,
} from '@/utils/format';
import { cn } from '@/utils/cn';

interface PlaybookPageProps {
  defaultPlaybook: Playbook | null;
  loading: boolean;
}

const NUMERIC_OPS = new Set(['gte', 'lte', 'eq']);

export function PlaybookPage({ defaultPlaybook, loading }: PlaybookPageProps) {
  const navigate = useNavigate();
  const [draft, setDraft] = useState<Playbook | null>(null);
  const [validating, setValidating] = useState(false);
  const [validation, setValidation] = useState<PlaybookValidationResponse | null>(null);
  const [savedBanner, setSavedBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const custom = loadSessionPlaybook<Playbook>();
    if (custom) {
      setDraft(custom);
    } else if (defaultPlaybook) {
      setDraft(structuredClone(defaultPlaybook));
    }
  }, [defaultPlaybook]);

  const toggleRule = (ruleId: string) => {
    setSavedBanner(null);
    setValidation(null);
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            rules: prev.rules.map((r) =>
              r.id === ruleId ? { ...r, enabled: !r.enabled } : r,
            ),
          }
        : prev,
    );
  };

  const toggleEscalation = (ruleId: string) => {
    setSavedBanner(null);
    setValidation(null);
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            rules: prev.rules.map((r) =>
              r.id === ruleId
                ? {
                    ...r,
                    escalation_policy: {
                      ...r.escalation_policy,
                      escalate_on_deviation: !r.escalation_policy.escalate_on_deviation,
                    },
                  }
                : r,
            ),
          }
        : prev,
    );
  };

  const updateThreshold = (ruleId: string, cIdx: number, raw: string) => {
    setSavedBanner(null);
    setValidation(null);
    const parsed = raw === '' ? '' : Number(raw);
    setDraft((prev) =>
      prev
        ? {
            ...prev,
            rules: prev.rules.map((r) =>
              r.id === ruleId
                ? {
                    ...r,
                    constraints: r.constraints.map((c, idx) =>
                      idx === cIdx
                        ? { ...c, value: raw === '' ? null : Number.isNaN(parsed) ? raw : parsed }
                        : c,
                    ),
                  }
                : r,
            ),
          }
        : prev,
    );
  };

  const handleValidateAndSave = async () => {
    if (!draft) return;
    setError(null);
    setSavedBanner(null);
    setValidating(true);
    try {
      const res = await validatePlaybook(draft);
      setValidation(res);
      if (res.valid) {
        saveSessionPlaybook(draft);
        setSavedBanner('Playbook validated and saved for this browser session.');
      }
    } catch (err) {
      setError(extractApiError(err));
    } finally {
      setValidating(false);
    }
  };

  const handleRestoreDefaults = () => {
    clearSessionPlaybook();
    setValidation(null);
    setError(null);
    if (defaultPlaybook) {
      setDraft(structuredClone(defaultPlaybook));
    }
    setSavedBanner('Restored default company playbook.');
  };

  if (loading || !draft) {
    return (
      <div className="flex items-center justify-center gap-2 py-20 text-[13px] text-text-muted">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading playbook...
      </div>
    );
  }

  const enabledCount = draft.rules.filter((r) => r.enabled).length;

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-[22px] font-semibold tracking-tight text-foreground">
              {draft.name}
            </h1>
            <Badge variant="outline" className="font-mono">
              v{draft.version}
            </Badge>
          </div>
          <p className="mt-1 text-[13px] text-text-secondary">
            {enabledCount} of {draft.rules.length} rules enabled. Changes apply to new reviews in this browser session only — original reference wording is preserved separately.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={handleRestoreDefaults}>
            <RotateCcw className="h-3.5 w-3.5" />
            Restore defaults
          </Button>
          <Button size="sm" onClick={() => void handleValidateAndSave()} disabled={validating}>
            {validating ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Save className="h-3.5 w-3.5" />
            )}
            Save configuration
          </Button>
          <Button variant="subtle" size="sm" onClick={() => navigate('/')}>
            <Play className="h-3.5 w-3.5" />
            Start review
          </Button>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-2.5 text-[12.5px] text-[#B91C1C]">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {savedBanner && (
        <div className="flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[12.5px] text-[#047857]">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{savedBanner}</span>
        </div>
      )}

      {validation && !validation.valid && (
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 space-y-1.5">
          <p className="text-[12.5px] font-semibold text-[#B91C1C]">
            Playbook validation failed ({validation.errors.length} error{validation.errors.length === 1 ? '' : 's'}):
          </p>
          <ul className="list-disc pl-5 text-[12px] text-[#991B1B] space-y-0.5">
            {validation.errors.map((e, i) => (
              <li key={i}>
                <span className="font-mono">{e.rule_id || e.field}</span>: {e.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="divide-y divide-border rounded-lg border border-border bg-surface shadow-[0_1px_2px_rgba(0,0,0,0.03)]">
        {draft.rules.map((rule) => {
          const origRule = defaultPlaybook?.rules.find((r) => r.id === rule.id);
          return (
            <div
              key={rule.id}
              className={cn(
                'p-5 transition-colors',
                !rule.enabled && 'bg-background/70 opacity-75',
              )}
            >
              <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                <div className="space-y-2 max-w-3xl">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[11.5px] font-semibold text-indigo-700 bg-primary-subtle rounded-[5px] px-1.5 py-0.5">
                      {rule.id}
                    </span>
                    <h2 className="text-[14px] font-semibold text-foreground">
                      {rule.category}
                    </h2>
                    <Badge variant="outline">{rule.evaluation_type}</Badge>
                    {rule.escalation_policy.escalate_on_deviation && (
                      <Badge variant="critical">Mandatory escalation on deviation</Badge>
                    )}
                  </div>

                  <div>
                    <p className="text-[11px] font-medium uppercase tracking-wide text-text-muted">
                      Original Reference Policy
                    </p>
                    <p className="mt-0.5 text-[13px] text-foreground leading-relaxed">
                      {rule.original_rule_text}
                    </p>
                  </div>

                  <p className="text-[12px] text-text-secondary">
                    <span className="font-medium text-foreground">Rationale:</span>{' '}
                    {rule.rationale}
                  </p>
                </div>

                <div className="flex flex-col gap-2 shrink-0">
                  <label className="flex items-center gap-2 cursor-pointer select-none text-[12.5px] font-medium text-foreground">
                    <input
                      type="checkbox"
                      checked={rule.enabled}
                      onChange={() => toggleRule(rule.id)}
                      className="h-4 w-4 rounded border-border-strong accent-[#4F46E5]"
                    />
                    {rule.enabled ? 'Enabled' : 'Disabled'}
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer select-none text-[11.5px] text-text-secondary">
                    <input
                      type="checkbox"
                      checked={rule.escalation_policy.escalate_on_deviation}
                      disabled={!rule.enabled}
                      onChange={() => toggleEscalation(rule.id)}
                      className="h-3.5 w-3.5 rounded border-border-strong accent-[#DC2626]"
                    />
                    Escalate deviations
                  </label>
                </div>
              </div>

              <div className="mt-3.5 grid gap-2.5 sm:grid-cols-2">
                {rule.constraints.map((c, idx) => {
                  const isNumeric = NUMERIC_OPS.has(c.operator);
                  const origVal = origRule?.constraints[idx]?.value;
                  const modified = isNumeric && c.value !== origVal;
                  return (
                    <div
                      key={idx}
                      className="flex items-center justify-between gap-3 rounded-md border border-border bg-background px-3 py-2"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 text-[11.5px]">
                          <span className="font-mono font-semibold text-foreground">
                            {rule.id}_C{idx + 1}
                          </span>
                          <span className="font-mono rounded bg-surface border border-border px-1.5 py-0.2 text-[10.5px] text-text-secondary">
                            {c.operator}
                          </span>
                          {modified && (
                            <Badge variant="default">Modified (was {String(origVal)})</Badge>
                          )}
                        </div>
                        {c.description && (
                          <p className="mt-0.5 text-[11px] text-text-muted truncate">
                            {c.description}
                          </p>
                        )}
                      </div>

                      {isNumeric ? (
                        <div className="flex items-center gap-1.5 shrink-0">
                          <input
                            type="number"
                            min={0}
                            step="any"
                            value={c.value === null || c.value === undefined ? '' : String(c.value)}
                            disabled={!rule.enabled}
                            onChange={(e) => updateThreshold(rule.id, idx, e.target.value)}
                            aria-label={`Threshold for ${rule.id}_C${idx + 1}`}
                            className="h-8 w-20 rounded-[6px] border border-border-strong bg-surface px-2 font-mono text-[12.5px] text-right text-foreground focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/15"
                          />
                          {c.unit && (
                            <span className="text-[11.5px] text-text-secondary">{c.unit}</span>
                          )}
                        </div>
                      ) : (
                        <Badge variant="neutral" className="shrink-0">
                          {c.operator === 'required' ? `Required (${String(c.value)})` : 'Semantic'}
                        </Badge>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
