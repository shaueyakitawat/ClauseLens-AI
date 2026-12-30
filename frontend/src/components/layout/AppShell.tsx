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
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className="shrink-0"
    >
      <rect width="24" height="24" rx="6" fill="#4F46E5" />
      <path
        d="M7 6.5C7 5.94772 7.44772 5.5 8 5.5H13L17 9.5V17.5C17 18.0523 16.5523 18.5 16 18.5H8C7.44772 18.5 7 18.0523 7 17.5V6.5Z"
        stroke="white"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <circle cx="11.5" cy="13" r="2.6" stroke="white" strokeWidth="1.4" />
      <path d="M13.5 15L15.2 16.7" stroke="white" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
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
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <header className="sticky top-0 z-30 h-[52px] shrink-0 border-b border-border bg-surface">
        <div className="flex h-full items-center justify-between gap-3 px-4">
          <div className="flex items-center gap-5 min-w-0">
            <Link to="/" className="flex items-center gap-2 shrink-0">
              <ClauseLensLogo />
              <span className="text-[14px] font-semibold tracking-tight text-foreground">
                ClauseLens
              </span>
              <span className="rounded-[4px] bg-primary-subtle px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-indigo-700">
                AI
              </span>
            </Link>

            <nav className="flex items-center gap-1" aria-label="Primary">
              <Link
                to="/"
                className={cn(
                  'rounded-[6px] px-2.5 py-1 text-[13px] font-medium transition-colors whitespace-nowrap',
                  isNewReview
                    ? 'bg-primary-subtle text-indigo-700'
                    : 'text-text-secondary hover:bg-slate-100 hover:text-foreground',
                )}
              >
                New Review
              </Link>
              <Link
                to="/playbook"
                className={cn(
                  'rounded-[6px] px-2.5 py-1 text-[13px] font-medium transition-colors whitespace-nowrap',
                  isPlaybook
                    ? 'bg-primary-subtle text-indigo-700'
                    : 'text-text-secondary hover:bg-slate-100 hover:text-foreground',
                )}
              >
                Playbook
              </Link>
            </nav>
          </div>

          <div className="flex items-center gap-2 min-w-0">
            {contextualActions}
            <div
              className="hidden sm:flex items-center gap-1.5 rounded-full border border-border bg-background px-2.5 py-1 text-[11px] font-medium text-text-secondary shrink-0"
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

      <main className={cn('flex-1 min-h-0', fullBleed ? 'flex flex-col' : 'mx-auto w-full max-w-6xl px-6 py-7')}>
        {children}
      </main>
    </div>
  );
}
