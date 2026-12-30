import { useMemo, useState } from 'react';
import { RotateCcw } from 'lucide-react';
import type {
  DecisionBucket,
  RiskFindingNode,
  RiskGraphData,
  RiskMapFilter,
} from './intelligenceMetrics';
import { cn } from '@/utils/cn';
import type { Severity } from '@/types/api';

interface ContractRiskMapProps {
  graph: RiskGraphData;
  filter: RiskMapFilter;
  onFilterChange: (next: RiskMapFilter) => void;
  onSelectFinding: (findingId: string) => void;
}

const FILTER_OPTIONS: Array<{ id: RiskMapFilter; label: string }> = [
  { id: 'all', label: 'All' },
  { id: 'critical_high', label: 'Critical & high' },
  { id: 'needs_attention', label: 'Needs attention' },
  { id: 'accepted', label: 'Accepted' },
  { id: 'advisory', label: 'Advisory' },
];

const DECISION_STYLE: Record<
  DecisionBucket,
  { stroke: string; fill: string; border: string; text: string; dot: string }
> = {
  AUTO_SUGGEST: {
    stroke: '#059669',
    fill: '#ECFDF5',
    border: '#A7F3D0',
    text: '#047857',
    dot: 'bg-[#059669]',
  },
  MANDATORY_ESCALATION: {
    stroke: '#DC2626',
    fill: '#FEF2F2',
    border: '#FECACA',
    text: '#B91C1C',
    dot: 'bg-[#DC2626]',
  },
  HUMAN_REVIEW: {
    stroke: '#D97706',
    fill: '#FFFBEB',
    border: '#FDE68A',
    text: '#92400E',
    dot: 'bg-[#D97706]',
  },
  REQUEST_CLARIFICATION: {
    stroke: '#2563EB',
    fill: '#EFF6FF',
    border: '#BFDBFE',
    text: '#1D4ED8',
    dot: 'bg-[#2563EB]',
  },
  INCOMPLETE: {
    stroke: '#B45309',
    fill: '#FEF3C7',
    border: '#FCD34D',
    text: '#92400E',
    dot: 'bg-[#B45309]',
  },
  COMPLIANT: {
    stroke: '#059669',
    fill: '#F0FDF4',
    border: '#BBF7D0',
    text: '#15803D',
    dot: 'bg-[#059669]',
  },
  ADVISORY: {
    stroke: '#4F46E5',
    fill: '#EEF2FF',
    border: '#C7D2FE',
    text: '#4338CA',
    dot: 'bg-[#4F46E5]',
  },
};

const SEVERITY_DOT_COLOR: Record<Severity, string> = {
  CRITICAL: '#DC2626',
  HIGH: '#EA580C',
  MEDIUM: '#D97706',
  LOW: '#64748B',
  INFORMATIONAL: '#2563EB',
};

type FocusTarget =
  | { kind: 'section'; id: string }
  | { kind: 'finding'; id: string }
  | { kind: 'decision'; id: DecisionBucket }
  | null;

// Deterministic SVG coordinate geometry (viewBox scales cleanly across 1366/1440/1920).
const SVG_W = 980;
const SEC_X = 20;
const SEC_W = 216;
const FIND_X = 330;
const FIND_W = 356;
const DEC_X = 772;
const DEC_W = 190;

const SEC_H = 48;
const FIND_H = 46;
const DEC_H = 46;
const GAP = 12;
const TOP_PAD = 42;
const BOT_PAD = 20;

function layoutColumn<T extends { id: string }>(
  items: T[],
  nodeH: number,
  totalH: number,
): Map<string, { y: number; cy: number }> {
  const map = new Map<string, { y: number; cy: number }>();
  const needed = items.length * nodeH + Math.max(0, items.length - 1) * GAP;
  const startY = TOP_PAD + Math.max(0, (totalH - TOP_PAD - BOT_PAD - needed) / 2);
  items.forEach((item, idx) => {
    const y = startY + idx * (nodeH + GAP);
    map.set(item.id, { y, cy: y + nodeH / 2 });
  });
  return map;
}

export function ContractRiskMap({
  graph,
  filter,
  onFilterChange,
  onSelectFinding,
}: ContractRiskMapProps) {
  const [hovered, setHovered] = useState<FocusTarget>(null);
  const [locked, setLocked] = useState<FocusTarget>(null);

  const activeFocus = hovered ?? locked;

  // Deterministic height computed from tallest column so labels never overlap.
  const svgH = useMemo(() => {
    const maxCount = Math.max(
      graph.sections.length,
      graph.findings.length,
      graph.decisions.length,
      1,
    );
    return Math.max(250, TOP_PAD + BOT_PAD + maxCount * (FIND_H + GAP) - GAP);
  }, [graph]);

  const secPos = useMemo(
    () => layoutColumn(graph.sections, SEC_H, svgH),
    [graph.sections, svgH],
  );
  const findPos = useMemo(
    () => layoutColumn(graph.findings, FIND_H, svgH),
    [graph.findings, svgH],
  );
  const decPos = useMemo(
    () => layoutColumn(graph.decisions, DEC_H, svgH),
    [graph.decisions, svgH],
  );

  // Connected subgraph highlighting.
  const highlighted = useMemo(() => {
    if (!activeFocus) return null;
    const secIds = new Set<string>();
    const findIds = new Set<string>();
    const decIds = new Set<DecisionBucket>();

    if (activeFocus.kind === 'section') {
      secIds.add(activeFocus.id);
      for (const f of graph.findings) {
        if (f.sectionId === activeFocus.id) {
          findIds.add(f.id);
          decIds.add(f.decisionBucket);
        }
      }
    } else if (activeFocus.kind === 'finding') {
      const f = graph.findings.find((item) => item.id === activeFocus.id);
      if (f) {
        secIds.add(f.sectionId);
        findIds.add(f.id);
        decIds.add(f.decisionBucket);
      }
    } else if (activeFocus.kind === 'decision') {
      decIds.add(activeFocus.id);
      for (const f of graph.findings) {
        if (f.decisionBucket === activeFocus.id) {
          secIds.add(f.sectionId);
          findIds.add(f.id);
        }
      }
    }
    return { secIds, findIds, decIds };
  }, [activeFocus, graph.findings]);

  const focusedFinding: RiskFindingNode | null = useMemo(() => {
    if (!activeFocus || activeFocus.kind !== 'finding') return null;
    return graph.findings.find((f) => f.id === activeFocus.id) || null;
  }, [activeFocus, graph.findings]);

  const toggleLock = (target: NonNullable<FocusTarget>) => {
    setLocked((cur) =>
      cur && cur.kind === target.kind && cur.id === target.id ? null : target,
    );
  };

  const handleReset = () => {
    setLocked(null);
    setHovered(null);
    onFilterChange('all');
  };

  return (
    <section className="rounded-xl border border-border bg-surface shadow-card overflow-hidden">
      {/* Header + Filter Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-border px-4 py-3">
        <div>
          <h2 className="text-[13.5px] font-semibold text-foreground">
            Contract risk relationship map
          </h2>
          <p className="text-[11.5px] text-text-muted">
            Contract sections → policy findings → required decisions. Click any finding to open its evidence in Review.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <div className="inline-flex flex-wrap rounded-[6px] border border-border bg-background p-0.5">
            {FILTER_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => {
                  onFilterChange(opt.id);
                  setLocked(null);
                }}
                className={cn(
                  'rounded-[4px] px-2 py-0.5 text-[11px] font-medium transition-colors',
                  filter === opt.id
                    ? 'bg-surface text-foreground shadow-sm'
                    : 'text-text-secondary hover:text-foreground',
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>
          {(filter !== 'all' || locked !== null) && (
            <button
              type="button"
              onClick={handleReset}
              className="inline-flex items-center gap-1 rounded-[6px] border border-border bg-surface px-2 py-1 text-[11px] font-medium text-text-secondary hover:bg-background hover:text-foreground"
            >
              <RotateCcw className="h-3 w-3" />
              Reset view
            </button>
          )}
        </div>
      </div>

      {/* Main Graph Area */}
      {graph.findings.length === 0 ? (
        <div className="px-4 py-10 text-center text-[12.5px] text-text-muted">
          No findings match the selected filter.{' '}
          <button
            type="button"
            onClick={handleReset}
            className="font-medium text-primary hover:underline"
          >
            Reset view
          </button>
        </div>
      ) : (
        <div className="relative max-h-[480px] overflow-y-auto overflow-x-hidden pane-scroll bg-[#FAFBFC] px-3 py-2">
          <svg
            viewBox={`0 0 ${SVG_W} ${svgH}`}
            className="block w-full h-auto"
            role="img"
            aria-label="Contract risk relationship map connecting sections, findings, and decision categories"
          >
            {/* Column Headers */}
            <text x={SEC_X} y={22} fontSize="10.5" fontWeight="600" fill="#64748B" letterSpacing="0.06em">
              CONTRACT SECTIONS ({graph.sections.length})
            </text>
            <text x={FIND_X} y={22} fontSize="10.5" fontWeight="600" fill="#64748B" letterSpacing="0.06em">
              POLICY FINDINGS ({graph.findings.length})
            </text>
            <text x={DEC_X} y={22} fontSize="10.5" fontWeight="600" fill="#64748B" letterSpacing="0.06em">
              DECISIONS ({graph.decisions.length})
            </text>

            {/* Edges: Section -> Finding */}
            <g>
              {graph.findings.map((f) => {
                const s = secPos.get(f.sectionId);
                const fp = findPos.get(f.id);
                if (!s || !fp) return null;
                const x1 = SEC_X + SEC_W;
                const x2 = FIND_X;
                const mx = (x1 + x2) / 2;
                const active = !highlighted || highlighted.findIds.has(f.id);
                const st = DECISION_STYLE[f.decisionBucket];
                return (
                  <path
                    key={`sf-${f.id}`}
                    d={`M ${x1} ${s.cy} C ${mx} ${s.cy}, ${mx} ${fp.cy}, ${x2} ${fp.cy}`}
                    fill="none"
                    stroke={active ? st.stroke : '#CBD5E1'}
                    strokeWidth={highlighted && active ? 2.4 : 1.5}
                    strokeOpacity={highlighted ? (active ? 0.92 : 0.14) : 0.56}
                    className="transition-all duration-150"
                  />
                );
              })}
            </g>

            {/* Edges: Finding -> Decision */}
            <g>
              {graph.findings.map((f) => {
                const fp = findPos.get(f.id);
                const dp = decPos.get(f.decisionBucket);
                if (!fp || !dp) return null;
                const x1 = FIND_X + FIND_W;
                const x2 = DEC_X;
                const mx = (x1 + x2) / 2;
                const active = !highlighted || highlighted.findIds.has(f.id);
                const st = DECISION_STYLE[f.decisionBucket];
                return (
                  <path
                    key={`fd-${f.id}`}
                    d={`M ${x1} ${fp.cy} C ${mx} ${fp.cy}, ${mx} ${dp.cy}, ${x2} ${dp.cy}`}
                    fill="none"
                    stroke={active ? st.stroke : '#CBD5E1'}
                    strokeWidth={highlighted && active ? 2.4 : 1.5}
                    strokeOpacity={highlighted ? (active ? 0.92 : 0.14) : 0.58}
                    className="transition-all duration-150"
                  />
                );
              })}
            </g>

            {/* Column 1: Section Nodes */}
            <g>
              {graph.sections.map((sec) => {
                const pos = secPos.get(sec.id)!;
                const active = !highlighted || highlighted.secIds.has(sec.id);
                const isLocked = locked?.kind === 'section' && locked.id === sec.id;
                return (
                  <g
                    key={sec.id}
                    transform={`translate(${SEC_X}, ${pos.y})`}
                    role="button"
                    tabIndex={0}
                    aria-label={`${sec.label} (${sec.findingIds.length} findings). Press Enter to focus.`}
                    style={{ cursor: 'pointer', opacity: active ? 1 : 0.28 }}
                    className="transition-opacity duration-150 outline-none"
                    onMouseEnter={() => setHovered({ kind: 'section', id: sec.id })}
                    onMouseLeave={() => setHovered(null)}
                    onFocus={() => setHovered({ kind: 'section', id: sec.id })}
                    onBlur={() => setHovered(null)}
                    onClick={() => toggleLock({ kind: 'section', id: sec.id })}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        toggleLock({ kind: 'section', id: sec.id });
                      }
                    }}
                  >
                    <rect
                      width={SEC_W}
                      height={SEC_H}
                      rx={7}
                      fill={sec.isUnlocated ? '#FEF3C7' : '#FFFFFF'}
                      stroke={isLocked ? '#4F46E5' : sec.isUnlocated ? '#F59E0B' : '#CBD5E1'}
                      strokeWidth={isLocked ? 2 : 1}
                    />
                    <text
                      x={11}
                      y={20}
                      fontSize="12"
                      fontWeight="600"
                      fill={sec.isUnlocated ? '#92400E' : '#111827'}
                    >
                      {sec.label.length > 26 ? `${sec.label.slice(0, 25)}…` : sec.label}
                    </text>
                    <text x={11} y={36} fontSize="10.5" fill="#64748B">
                      {sec.sublabel}
                    </text>
                    <rect
                      x={SEC_W - 28}
                      y={14}
                      width={20}
                      height={19}
                      rx={4}
                      fill="#F1F5F9"
                    />
                    <text
                      x={SEC_W - 18}
                      y={27}
                      fontSize="10.5"
                      fontWeight="600"
                      textAnchor="middle"
                      fill="#475569"
                    >
                      {sec.findingIds.length}
                    </text>
                  </g>
                );
              })}
            </g>

            {/* Column 2: Finding Nodes */}
            <g>
              {graph.findings.map((f) => {
                const pos = findPos.get(f.id)!;
                const active = !highlighted || highlighted.findIds.has(f.id);
                const st = DECISION_STYLE[f.decisionBucket];
                return (
                  <g
                    key={f.id}
                    transform={`translate(${FIND_X}, ${pos.y})`}
                    role="button"
                    tabIndex={0}
                    aria-label={`${f.findingId}: ${f.title}. ${f.sectionLabel}. ${f.decisionLabel}. Press Enter to open in Review.`}
                    style={{ cursor: 'pointer', opacity: active ? 1 : 0.24 }}
                    className="transition-opacity duration-150 outline-none"
                    onMouseEnter={() => setHovered({ kind: 'finding', id: f.id })}
                    onMouseLeave={() => setHovered(null)}
                    onFocus={() => setHovered({ kind: 'finding', id: f.id })}
                    onBlur={() => setHovered(null)}
                    onClick={() => onSelectFinding(f.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        onSelectFinding(f.id);
                      }
                    }}
                  >
                    <rect
                      width={FIND_W}
                      height={FIND_H}
                      rx={7}
                      fill="#FFFFFF"
                      stroke={highlighted && active ? st.stroke : '#E5E7EB'}
                      strokeWidth={highlighted && active ? 1.8 : 1}
                    />
                    {/* Left decision accent bar */}
                    <rect
                      x={0}
                      y={0}
                      width={4}
                      height={FIND_H}
                      rx={2}
                      fill={st.stroke}
                    />
                    {/* Independent severity dot */}
                    <circle
                      cx={15}
                      cy={16}
                      r={3.5}
                      fill={SEVERITY_DOT_COLOR[f.severity]}
                    />
                    <text x={24} y={20} fontSize="11.5" fontWeight="600" fill="#111827">
                      {f.shortTitle}
                    </text>
                    <text
                      x={13}
                      y={36}
                      fontSize="10"
                      fontFamily="ui-monospace, SFMono-Regular, monospace"
                      fill="#64748B"
                    >
                      {f.findingId}
                      {f.ruleId ? ` · ${f.ruleId}` : ' · Advisory'}
                      {` · ${f.severity}`}
                      {f.humanDecision !== 'PENDING' ? ` · ${f.humanDecision}` : ''}
                    </text>
                  </g>
                );
              })}
            </g>

            {/* Column 3: Decision Category Nodes */}
            <g>
              {graph.decisions.map((dec) => {
                const pos = decPos.get(dec.id)!;
                const active = !highlighted || highlighted.decIds.has(dec.id);
                const isLocked = locked?.kind === 'decision' && locked.id === dec.id;
                const st = DECISION_STYLE[dec.id];
                return (
                  <g
                    key={dec.id}
                    transform={`translate(${DEC_X}, ${pos.y})`}
                    role="button"
                    tabIndex={0}
                    aria-label={`${dec.label} (${dec.findingIds.length} findings). Press Enter to highlight.`}
                    style={{ cursor: 'pointer', opacity: active ? 1 : 0.25 }}
                    className="transition-opacity duration-150 outline-none"
                    onMouseEnter={() => setHovered({ kind: 'decision', id: dec.id })}
                    onMouseLeave={() => setHovered(null)}
                    onFocus={() => setHovered({ kind: 'decision', id: dec.id })}
                    onBlur={() => setHovered(null)}
                    onClick={() => toggleLock({ kind: 'decision', id: dec.id })}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        toggleLock({ kind: 'decision', id: dec.id });
                      }
                    }}
                  >
                    <rect
                      width={DEC_W}
                      height={DEC_H}
                      rx={7}
                      fill={st.fill}
                      stroke={isLocked ? '#4F46E5' : st.border}
                      strokeWidth={isLocked ? 2 : 1.2}
                    />
                    <text x={12} y={21} fontSize="11.5" fontWeight="600" fill={st.text}>
                      {dec.label}
                    </text>
                    <text x={12} y={36} fontSize="10.5" fill={st.text} opacity={0.85}>
                      {dec.findingIds.length} {dec.findingIds.length === 1 ? 'finding' : 'findings'}
                    </text>
                  </g>
                );
              })}
            </g>
          </svg>
        </div>
      )}

      {/* Detail tooltip strip + compact legend */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface px-4 py-2 text-[11px]">
        <div className="min-w-0 text-text-secondary">
          {focusedFinding ? (
            <span>
              <strong className="font-mono text-foreground">{focusedFinding.findingId}</strong>
              {' — '}
              <strong className="text-foreground">{focusedFinding.title}</strong>
              {' · '}
              {focusedFinding.sectionLabel}
              {' · '}
              {focusedFinding.ruleId || 'Outside playbook'}
              {' · '}
              {focusedFinding.decisionLabel}
              <span className="ml-1.5 text-primary">(click to view evidence)</span>
            </span>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              {([
                ['AUTO_SUGGEST', 'Auto-suggest'],
                ['MANDATORY_ESCALATION', 'Escalation'],
                ['HUMAN_REVIEW', 'Human review'],
                ['REQUEST_CLARIFICATION', 'Clarify'],
                ['ADVISORY', 'Advisory'],
                ['INCOMPLETE', 'Incomplete'],
              ] as Array<[DecisionBucket, string]>).map(([bucket, label]) => (
                <span key={bucket} className="inline-flex items-center gap-1.5 text-text-muted">
                  <span className={cn('h-2 w-2 rounded-full', DECISION_STYLE[bucket].dot)} />
                  {label}
                </span>
              ))}
            </div>
          )}
        </div>
        <span className="text-[10.5px] text-text-muted shrink-0">
          Dot on finding = risk severity (independent of decision)
        </span>
      </div>
    </section>
  );
}
