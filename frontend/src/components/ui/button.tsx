import * as React from 'react';
import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '@/utils/cn';

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-[8px] text-[13px] font-medium transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 disabled:pointer-events-none disabled:opacity-50',
  {
    variants: {
      variant: {
        default: 'bg-primary text-white hover:bg-primary-hover shadow-[0_1px_2px_rgba(55,48,163,0.2)]',
        gradient: 'btn-indigo-gradient text-white',
        secondary: 'border border-border bg-surface text-foreground hover:bg-slate-50 hover:border-border-strong shadow-[0_1px_2px_rgba(15,23,42,0.03)]',
        outline: 'border border-border-strong bg-surface text-foreground hover:bg-slate-50',
        subtle: 'bg-primary-subtle text-indigo-700 hover:bg-indigo-100',
        danger: 'border border-rose-200 bg-rose-50 text-[#E11D48] hover:bg-rose-100',
        ghost: 'text-text-secondary hover:bg-slate-200/60 hover:text-foreground',
        success: 'bg-[#059669] text-white hover:bg-emerald-700 shadow-sm',
      },
      size: {
        default: 'h-9 px-3.5',
        sm: 'h-8 px-2.5 text-[12px]',
        xs: 'h-7 px-2 text-[11px]',
        lg: 'h-10 px-4 text-[13.5px]',
        icon: 'h-8 w-8',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, ...props }, ref) => (
    <button
      ref={ref}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  ),
);
Button.displayName = 'Button';
