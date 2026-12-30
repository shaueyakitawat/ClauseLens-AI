import type { ReactNode } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { cn } from '@/utils/cn';
import type { HealthResponse } from '@/types/api';

interface AppShellProps {
  health: HealthResponse | null;
  connected: boolean;
  contextualActions?: ReactNode;
  fullBleed?: boolean;
  children: ReactNode;
}

function ClauseLensLogo() {
  return (
    <div
      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] shadow-[0_2px_6px_-1px_rgba(79,70,229,0.45)]"
      style={{ background: 'linear-gradient(135deg, #6366F1 0%, #4F46E5 55%, #3730A3 100%)' }}
      aria-hidden="true"
    >
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <path
          d="M6.5 4.5C6.5 3.94772 6.94772 3.5 7.5 3.5H13.5L18.5 8.5V19.5C18.5 20.0523 18.0523 20.5 17.5 20.5H7.5C6.94772 20.5 6.5 20.0523 6.5 19.5V4.5Z"
          stroke="white"
          strokeWidth="1.75"
          strokeLinejoin="round"
        />
        <circle cx="11.5" cy="13.5" r="2.8" stroke="white" strokeWidth="1.7" />
        <path d="M13.8 15.8L15.8 17.8" stroke="white" strokeWidth="1.7" strokeLinecap="round" />
      </svg>
    </div>
  );
}

export function AppShell({
  health,
  connected,
  contextualActions,
  fullBleed = false,
  children,
}: AppShellProps) {
  const { pathname } = useLocation();
  const isPlaybook = pathname.startsWith('/playbook');
  const isNewReview = pathname === '/';

  const aiLabel = !connected
    ? 'Offline'
    : health?.ai_provider_verified
      ? `${health.llm_model || 'Gemini'} verified`
      : health?.ai_provider_configured
        ? `${health.llm_model || 'Gemini'} configured`
        : 'API connected';

  const dotColor = !connected
    ? 'bg-red-500'
    : health?.ai_provider_verified
      ? 'bg-emerald-500'
      : health?.ai_provider_configured
        ? 'bg-amber-500'
        : 'bg-blue-500';

  return (
    <div
      className={cn(
        'flex min-h-screen flex-col text-foreground',
        isNewReview ? 'ambient-mesh' : 'bg-background',
      )}
    >
      <header className="glass-surface sticky top-0 z-30 h-[52px] shrink-0 border-b">
        <div className="mx-auto flex h-full w-full items-center justify-between gap-3 px-4 lg:px-5">
          <div className="flex items-center gap-5 min-w-0">
            <Link to="/" className="flex items-center gap-2 shrink-0 group">
              <ClauseLensLogo />
              <span className="text-[14.5px] font-semibold tracking-tight text-foreground">
                ClauseLens
              </span>
              <span className="rounded-[5px] border border-indigo-200/80 bg-primary-subtle px-1.5 py-0.5 text-[9.5px] font-semibold uppercase tracking-wider text-indigo-700">
                AI
              </span>
            </Link>

            <nav className="flex items-center gap-1" aria-label="Primary">
              <Link
                to="/"
                className={cn(
                  'rounded-[7px] px-2.5 py-1 text-[13px] font-medium transition-all duration-150 whitespace-nowrap',
                  isNewReview
                    ? 'bg-primary-subtle text-indigo-700 shadow-[inset_0_0_0_1px_rgba(99,102,241,0.18)]'
                    : 'text-text-secondary hover:bg-slate-200/60 hover:text-foreground',
                )}
              >
                New Review
              </Link>
              <Link
                to="/playbook"
                className={cn(
                  'rounded-[7px] px-2.5 py-1 text-[13px] font-medium transition-all duration-150 whitespace-nowrap',
                  isPlaybook
                    ? 'bg-primary-subtle text-indigo-700 shadow-[inset_0_0_0_1px_rgba(99,102,241,0.18)]'
                    : 'text-text-secondary hover:bg-slate-200/60 hover:text-foreground',
                )}
              >
                Playbook
              </Link>
            </nav>
          </div>

          <div className="flex items-center gap-2 min-w-0">
            {contextualActions}
            <div
              className="hidden sm:flex items-center gap-1.5 rounded-full border border-border/90 bg-white/80 px-2.5 py-1 text-[11px] font-medium text-text-secondary shrink-0 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
              title={
                connected
                  ? `Backend ${health?.version || ''} · ${health?.environment || ''} · ${
                      health?.ai_provider_verified
                        ? 'Gemini verified by live API call'
                        : health?.ai_provider_configured
                          ? 'Gemini credentials configured (not yet verified this session)'
                          : 'AI provider not configured'
                    }`
                  : 'Unable to reach backend API'
              }
            >
              <span className={cn('h-1.5 w-1.5 rounded-full shrink-0', dotColor)} />
              <span className="truncate max-w-[160px]">{aiLabel}</span>
            </div>
          </div>
        </div>
      </header>

      <main
        className={cn(
          'flex-1 min-h-0',
          fullBleed
            ? 'flex flex-col'
            : isNewReview
              ? 'mx-auto w-full max-w-[1200px] px-5 py-4 lg:py-5'
              : 'mx-auto w-full max-w-6xl px-6 py-6',
        )}
      >
        {children}
      </main>
    </div>
  );
}
