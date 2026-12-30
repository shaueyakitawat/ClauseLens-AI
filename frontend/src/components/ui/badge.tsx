import * as React from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/utils/cn';

const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-[6px] border px-2 py-0.5 text-[11px] font-medium leading-4 whitespace-nowrap',
  {
    variants: {
      variant: {
        default: 'border-indigo-200/90 bg-primary-subtle text-indigo-700',
        neutral: 'border-border bg-slate-100/90 text-text-secondary',
        outline: 'border-border bg-surface text-text-secondary',
        critical: 'border-rose-200 bg-rose-50 text-[#E11D48]',
        high: 'border-orange-200 bg-orange-50 text-[#EA580C]',
        warning: 'border-amber-200 bg-amber-50 text-[#B45309]',
        success: 'border-emerald-200 bg-emerald-50 text-[#059669]',
        info: 'border-blue-200 bg-blue-50 text-[#2563EB]',
      },
    },
    defaultVariants: {
      variant: 'neutral',
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <span className={cn(badgeVariants({ variant }), className)} {...props} />
  );
}
