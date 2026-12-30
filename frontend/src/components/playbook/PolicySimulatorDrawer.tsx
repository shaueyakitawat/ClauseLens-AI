import { useMemo, useState } from 'react';
import { ArrowRight, FlaskConical, Loader2 } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { extractApiError, simulatePolicy } from '@/services/api';
import type { Playbook, SimulationResponse } from '@/types/api';
import { cn } from '@/utils/cn';

interface PolicySimulatorDrawerProps {
  reviewId: string;
  playbook?: Playbook | null;
}

interface NumericOption {
  key: string;
  ruleId: string;
  constraintId: string;
  category: string;
  operator: string;
  currentValue: number;
  unit: string;
}

export function PolicySimulatorDrawer({ reviewId, playbook }: PolicySimulatorDrawerProps) {
  const options = useMemo<NumericOption[]>(() => {
    if (!playbook) return [];
    const list: NumericOption[] = [];
    for (const rule of playbook.rules) {
      rule.constraints.forEach((c, idx) => {
        if (['gte', 'lte', 'eq'].includes(c.operator) && typeof c.value === 'number') {
          const cid = `${rule.id}_C${idx + 1}`;
          list.push({
            key: `${rule.id}:${cid}`,
            ruleId: rule.id,
            constraintId: cid,
            category: rule.category,
            operator: c.operator,
            currentValue: c.value,
            unit: c.unit || '',
          });
        }
      });
    }
    return list;
  }, [playbook]);

  const [selectedKey, setSelectedKey] = useState(options[0]?.key || '');
  const activeOption = options.find((o) => o.key === selectedKey) || options[0];

  const [proposedValue, setProposedValue] = useState<string>(
    activeOption ? String(activeOption.currentValue) : '',
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SimulationResponse | null>(null);

  const handleSelectOption = (key: string) => {
    setSelectedKey(key);
    const opt = options.find((o) => o.key === key);
    if (opt) setProposedValue(String(opt.currentValue));
    setResult(null);
    setError(null);
  };

  const handleSimulate = async () => {
    if (!activeOption) return;
    const num = Number(proposedValue);
    if (proposedValue.trim() === '' || Number.isNaN(num) || num < 0) {
      setError('Enter a valid non-negative numeric threshold.');
      return;
    }
    setError(null);
    setLoading(true);
    try {
      const resp = await simulatePolicy(reviewId, [
        {
          rule_id: activeOption.ruleId,
          constraint_id: activeOption.constraintId,
          value: num,
          unit: activeOption.unit || undefined,
        },
      ]);
      setResult(resp);
    } catch (err) {
      setError(extractApiError(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-5 p-5">
      <div className="rounded-md border border-indigo-200 bg-primary-subtle px-3.5 py-2.5 text-[12px] text-indigo-800">
        <strong>What-if analysis — original review unchanged.</strong> Evaluates deterministic numeric rules against existing extracted values without calling Gemini.
      </div>

      {options.length === 0 ? (
        <p className="text-[12.5px] text-text-muted">
          No numeric playbook constraints available in this review snapshot.
        </p>
      ) : (
        <div className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="sim-rule-select" className="block text-[12px] font-medium text-foreground">
              Select numeric policy constraint
            </label>
            <select
              id="sim-rule-select"
              value={activeOption?.key || ''}
              onChange={(e) => handleSelectOption(e.target.value)}
              className="h-9 w-full rounded-[7px] border border-border-strong bg-surface px-3 text-[12.5px] text-foreground focus:border-primary focus:outline-none"
            >
              {options.map((opt) => (
                <option key={opt.key} value={opt.key}>
                  {opt.ruleId} ({opt.constraintId}) — {opt.category} ({opt.operator} {opt.currentValue} {opt.unit})
                </option>
              ))}
            </select>
          </div>

          {activeOption && (
            <div className="grid grid-cols-2 gap-3">
              <div className="rounded-md border border-border bg-background px-3 py-2.5">
                <p className="text-[10.5px] uppercase tracking-wide text-text-muted">Existing threshold</p>
                <p className="mt-1 font-mono text-[14px] font-semibold text-foreground">
                  {activeOption.operator} {activeOption.currentValue} {activeOption.unit}
                </p>
              </div>
              <div className="rounded-md border border-border bg-surface px-3 py-2">
                <label htmlFor="sim-value-input" className="block text-[10.5px] uppercase tracking-wide text-text-muted">
                  Proposed ({activeOption.unit || 'value'})
                </label>
                <input
                  id="sim-value-input"
                  type="number"
                  min={0}
                  step="any"
                  value={proposedValue}
                  onChange={(e) => setProposedValue(e.target.value)}
                  className="mt-1 h-7 w-full rounded-[5px] border border-border-strong bg-surface px-2 font-mono text-[13.5px] font-semibold text-foreground focus:border-primary focus:outline-none"
                />
              </div>
            </div>
          )}

          <Button className="w-full" onClick={() => void handleSimulate()} disabled={loading || !activeOption}>
            {loading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FlaskConical className="h-4 w-4" />
            )}
            Simulate threshold
          </Button>
        </div>
      )}

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12px] text-[#B91C1C]">
          {error}
        </div>
      )}

      {result && result.results.map((item) => (
        <div
          key={`${item.rule_id}-${item.constraint_id}`}
          className="rounded-lg border border-border bg-surface p-4 space-y-3"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[12px] font-semibold text-foreground">
              {item.rule_id} / {item.constraint_id}
            </span>
            <Badge variant="outline">
              Contract: {String(item.actual_contract_value ?? 'Missing')} {item.actual_contract_unit || ''}
            </Badge>
          </div>

          <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2">
            <div className="rounded-md border border-border bg-background p-3 text-center">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-text-muted">Before</p>
              <p
                className={cn(
                  'mt-1 font-mono text-[13px] font-semibold',
                  item.previous_numerical_result === 'PASS'
                    ? 'text-success'
                    : item.previous_numerical_result === 'FAIL'
                      ? 'text-critical'
                      : 'text-text-secondary',
                )}
              >
                {item.previous_numerical_result || 'N/A'}
              </p>
            </div>
            <ArrowRight className="h-4 w-4 text-text-muted" />
            <div className="rounded-md border border-indigo-200 bg-primary-subtle/60 p-3 text-center">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-indigo-700">After</p>
              <p
                className={cn(
                  'mt-1 font-mono text-[13px] font-semibold',
                  item.simulated_numerical_result === 'PASS'
                    ? 'text-success'
                    : item.simulated_numerical_result === 'FAIL'
                      ? 'text-critical'
                      : 'text-warning',
                )}
              >
                {item.simulated_numerical_result}
              </p>
            </div>
          </div>

          <p className="text-[12px] leading-relaxed text-text-secondary">
            {item.explanation}
          </p>

          {item.affected_findings.length > 0 && (
            <p className="text-[11.5px] text-text-muted">
              Affected finding(s):{' '}
              <span className="font-mono text-foreground">{item.affected_findings.join(', ')}</span>
            </p>
          )}

          {item.requires_full_reanalysis && (
            <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[11.5px] text-[#92400E]">
              This change requires full semantic reanalysis — simulated compliance does not establish legal approval.
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
