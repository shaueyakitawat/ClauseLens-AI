import { Info } from 'lucide-react';
import type { TrustScorecardMetrics } from './intelligenceMetrics';
import { cn } from '@/utils/cn';

interface TrustScorecardProps {
  metrics: TrustScorecardMetrics;
}

function MetricTile({
  label,
  value,
  percentage,
  subtitle,
  tooltip,
  barColor,
}: {
  label: string;
  value: string;
  percentage: number | null;
  subtitle: string;
  tooltip: string;
  barColor: string;
}) {
  return (
    <div className="rounded-xl border border-border bg-surface px-4 py-3.5 shadow-card transition-shadow duration-150 hover:shadow-paper">
      <div className="flex items-center justify-between gap-1.5">
        <span className="text-[11.5px] font-medium text-text-secondary">{label}</span>
        <span
          className="inline-flex h-4 w-4 cursor-help items-center justify-center rounded-full text-text-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          title={tooltip}
          aria-label={`${label}: ${tooltip}`}
          tabIndex={0}
        >
          <Info className="h-3.5 w-3.5" />
        </span>
      </div>

      <div className="mt-1 flex items-baseline gap-2">
        <span className="font-mono text-[20px] font-semibold leading-tight text-foreground">
          {value}
        </span>
        {percentage !== null ? (
          <span className="font-mono text-[11.5px] font-medium text-text-muted">
            {percentage}%
          </span>
        ) : (
          <span className="text-[11px] text-text-muted">no denominator</span>
        )}
      </div>

      <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-background">
        {percentage !== null ? (
          <div
            className={cn('h-full rounded-full transition-all duration-300', barColor)}
            style={{ width: `${Math.max(0, Math.min(100, percentage))}%` }}
          />
        ) : (
          <div className="h-full w-full bg-border/60" />
        )}
      </div>

      <p className="mt-1.5 text-[11px] leading-snug text-text-muted">{subtitle}</p>
    </div>
  );
}

export function TrustScorecard({ metrics }: TrustScorecardProps) {
  const { policyCoverage, evidenceVerification, redlineVerification, humanIntervention } =
    metrics;

  const covParts = [`${policyCoverage.totalEnabledRules} active`];
  if (policyCoverage.incompleteCount > 0) {
    covParts.push(`${policyCoverage.incompleteCount} incomplete`);
  }
  if (policyCoverage.notApplicableCount > 0) {
    covParts.push(`${policyCoverage.notApplicableCount} N/A`);
  }

  const evParts: string[] = [];
  if (evidenceVerification.missingClauseCount > 0) {
    evParts.push(`${evidenceVerification.missingClauseCount} missing clause excl.`);
  }
  if (evidenceVerification.unverifiedCount > 0) {
    evParts.push(`${evidenceVerification.unverifiedCount} unverified`);
  }
  if (evParts.length === 0) evParts.push('All quoted findings verified');

  const repParts: string[] = [];
  if (redlineVerification.requiresReviewCount > 0) {
    repParts.push(`${redlineVerification.requiresReviewCount} need review`);
  }
  if (redlineVerification.invalidCount > 0) {
    repParts.push(`${redlineVerification.invalidCount} invalid`);
  }
  if (redlineVerification.noReplacementCount > 0) {
    repParts.push(`${redlineVerification.noReplacementCount} w/o draft`);
  }

  const hiParts: string[] = [
    `${humanIntervention.humanReviewCount} review`,
    `${humanIntervention.mandatoryEscalationCount} escalation`,
    `${humanIntervention.clarificationCount} clarify`,
  ];
  if (humanIntervention.incompleteCount > 0) {
    hiParts.push(`${humanIntervention.incompleteCount} incomplete`);
  }

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <MetricTile
        label="Policy Coverage"
        value={policyCoverage.displayValue}
        percentage={policyCoverage.percentage}
        subtitle={covParts.join(' · ')}
        tooltip="Fully evaluated applicable enabled playbook rules ÷ total applicable enabled rules (excludes confirmed N/A). Coverage is NOT contractual compliance."
        barColor={policyCoverage.incompleteCount > 0 ? 'bg-warning' : 'bg-primary'}
      />
      <MetricTile
        label="Evidence Verification"
        value={evidenceVerification.displayValue}
        percentage={evidenceVerification.percentage}
        subtitle={evParts.join(' · ')}
        tooltip="Findings with verbatim source quotes verified in Python ÷ findings requiring source evidence (excludes missing clauses with no quote). Source matching does not prove legal equivalence."
        barColor={evidenceVerification.unverifiedCount > 0 ? 'bg-warning' : 'bg-success'}
      />
      <MetricTile
        label="Redline Verification"
        value={redlineVerification.displayValue}
        percentage={redlineVerification.percentage}
        subtitle={repParts.join(' · ') || 'No replacements generated'}
        tooltip="Generated replacement suggestions independently validated as VERIFIED ÷ all generated replacement suggestions."
        barColor="bg-primary"
      />
      <div className="rounded-xl border border-border bg-surface px-4 py-3.5 shadow-card transition-shadow duration-150 hover:shadow-paper">
        <div className="flex items-center justify-between gap-1.5">
          <span className="text-[11.5px] font-medium text-text-secondary">
            Human Intervention
          </span>
          <span
            className="inline-flex h-4 w-4 cursor-help items-center justify-center rounded-full text-text-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            title="Distinct unresolved findings requiring HUMAN_REVIEW, MANDATORY_ESCALATION, or REQUEST_CLARIFICATION (excludes ACCEPTED and REJECTED findings)."
            aria-label="Human Intervention calculation details"
            tabIndex={0}
          >
            <Info className="h-3.5 w-3.5" />
          </span>
        </div>
        <div className="mt-1 flex items-baseline gap-2">
          <span className="font-mono text-[20px] font-semibold leading-tight text-foreground">
            {humanIntervention.totalUnresolved}
          </span>
          <span className="text-[11.5px] text-text-muted">unresolved findings</span>
        </div>
        <div className="mt-2 flex h-1.5 w-full overflow-hidden rounded-full bg-background">
          {humanIntervention.totalUnresolved > 0 ? (
            <>
              <div
                className="h-full bg-critical"
                style={{
                  width: `${(humanIntervention.mandatoryEscalationCount / humanIntervention.totalUnresolved) * 100}%`,
                }}
              />
              <div
                className="h-full bg-warning"
                style={{
                  width: `${(humanIntervention.humanReviewCount / humanIntervention.totalUnresolved) * 100}%`,
                }}
              />
              <div
                className="h-full bg-info"
                style={{
                  width: `${(humanIntervention.clarificationCount / humanIntervention.totalUnresolved) * 100}%`,
                }}
              />
            </>
          ) : null}
        </div>
        <p className="mt-1.5 text-[11px] leading-snug text-text-muted">
          {hiParts.join(' · ')}
        </p>
      </div>
    </div>
  );
}
