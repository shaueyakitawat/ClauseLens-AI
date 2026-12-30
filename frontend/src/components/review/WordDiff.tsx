import { useMemo } from 'react';
import { diffWords } from 'diff';
import { cn } from '@/utils/cn';

interface WordDiffProps {
  original: string;
  proposed: string;
  className?: string;
}

/** Safe React word-level diff renderer (never injects raw HTML). */
export function WordDiff({ original, proposed, className }: WordDiffProps) {
  const parts = useMemo(() => diffWords(original || '', proposed || ''), [original, proposed]);

  return (
    <span className={cn('leading-relaxed', className)}>
      {parts.map((part, idx) => {
        if (part.added) {
          return (
            <ins
              key={idx}
              className="rounded-[3px] bg-emerald-50 px-0.5 text-[#047857] no-underline border-b border-emerald-300"
            >
              {part.value}
            </ins>
          );
        }
        if (part.removed) {
          return (
            <del
              key={idx}
              className="rounded-[3px] bg-red-50 px-0.5 text-[#B91C1C] line-through decoration-red-400"
            >
              {part.value}
            </del>
          );
        }
        return <span key={idx}>{part.value}</span>;
      })}
    </span>
  );
}
