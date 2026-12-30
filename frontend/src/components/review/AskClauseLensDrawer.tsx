import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import {
  ArrowUpRight,
  Loader2,
  MessageSquareText,
  Send,
  Trash2,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Drawer } from '@/components/ui/drawer';
import {
  askContractQuestion,
  extractApiError,
  type ChatCitation,
  type ChatMessagePayload,
  type GroundingStatus,
} from '@/services/api';

interface AskClauseLensDrawerProps {
  open: boolean;
  onClose: () => void;
  reviewId: string;
  onSelectCitation: (citation: ChatCitation) => void;
}

interface UiChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  citations?: ChatCitation[];
  grounding_status?: GroundingStatus;
  suggested_questions?: string[];
  context_truncated?: boolean;
  incomplete_analysis?: boolean;
  error?: boolean;
}

const INITIAL_SUGGESTIONS = [
  'What are the biggest risks?',
  'Who owns the data?',
  'Which clauses require escalation?',
  'What should I negotiate first?',
  'What changes have I accepted?',
  'Why is this contract blocked?',
];

const GROUNDING_META: Record<
  GroundingStatus,
  { label: string; variant: 'success' | 'warning' | 'neutral' }
> = {
  GROUNDED: { label: 'Grounded', variant: 'success' },
  PARTIALLY_GROUNDED: { label: 'Partially grounded', variant: 'warning' },
  INSUFFICIENT_EVIDENCE: { label: 'Insufficient evidence', variant: 'neutral' },
};

export function AskClauseLensDrawer({
  open,
  onClose,
  reviewId,
  onSelectCitation,
}: AskClauseLensDrawerProps) {
  const [messages, setMessages] = useState<UiChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  // Scope conversation history strictly to active reviewId.
  useEffect(() => {
    setMessages([]);
    setInput('');
    setLoading(false);
  }, [reviewId]);

  useEffect(() => {
    if (open) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, open, loading]);

  const sendQuestion = async (raw: string) => {
    const question = raw.trim();
    if (!question || loading || question.length > 1000) return;

    const historyPayload: ChatMessagePayload[] = messages
      .filter((m) => !m.error)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.content }));

    const userMsg: UiChatMessage = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: question,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    setLoading(true);

    try {
      const resp = await askContractQuestion(reviewId, question, historyPayload);
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          content: resp.answer,
          citations: resp.citations,
          grounding_status: resp.grounding_status,
          suggested_questions: resp.suggested_questions,
          context_truncated: resp.context_truncated,
          incomplete_analysis: resp.incomplete_analysis,
        },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: 'assistant',
          content: extractApiError(err) || 'Unable to answer right now. Please try again.',
          error: true,
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void sendQuestion(input);
    }
  };

  const lastAssistantSuggestions = [...messages]
    .reverse()
    .find((m) => m.role === 'assistant' && m.suggested_questions?.length)?.suggested_questions;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="Ask ClauseLens"
      subtitle="Grounded in your current contract review"
      widthClass="max-w-full sm:max-w-[432px]"
    >
      <div className="flex h-full min-h-[calc(100vh-64px)] flex-col bg-background/40">
        {/* Scrollable conversation */}
        <div className="flex-1 overflow-y-auto pane-scroll px-4 py-4 space-y-3">
          {messages.length === 0 ? (
            <div className="space-y-3 pt-2">
              <div className="flex items-start gap-2.5 rounded-xl border border-indigo-200/70 bg-indigo-50/45 p-3.5">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary text-white">
                  <MessageSquareText className="h-3.5 w-3.5" />
                </div>
                <div className="space-y-0.5 text-[12px]">
                  <p className="font-medium text-foreground">
                    Ask anything about this contract
                  </p>
                  <p className="text-text-muted leading-snug">
                    Answers cite verified clauses and findings from this review only.
                  </p>
                </div>
              </div>

              <div className="space-y-1.5">
                <p className="text-[11px] font-medium uppercase tracking-wide text-text-muted">
                  Suggested questions
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {INITIAL_SUGGESTIONS.map((q) => (
                    <button
                      key={q}
                      type="button"
                      disabled={loading}
                      onClick={() => void sendQuestion(q)}
                      className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-left text-[12px] text-text-secondary transition-colors hover:border-primary/40 hover:bg-primary-subtle/40 hover:text-indigo-700"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            messages.map((m) => (
              <div
                key={m.id}
                className={m.role === 'user' ? 'flex justify-end' : 'flex justify-start'}
              >
                <div
                  className={
                    m.role === 'user'
                      ? 'max-w-[85%] rounded-xl rounded-br-sm bg-primary px-3 py-2 text-[12.5px] leading-relaxed text-white shadow-sm'
                      : m.error
                        ? 'max-w-[94%] rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-[12.5px] text-[#BE123C]'
                        : 'max-w-[94%] space-y-2 rounded-xl rounded-bl-sm border border-border bg-surface px-3.5 py-2.5 text-[12.5px] leading-relaxed text-foreground shadow-sm'
                  }
                >
                  <p className="whitespace-pre-wrap">{m.content}</p>

                  {m.role === 'assistant' && !m.error && (
                    <div className="space-y-1.5 pt-1 border-t border-border/70">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {m.grounding_status && (
                          <Badge variant={GROUNDING_META[m.grounding_status].variant}>
                            {GROUNDING_META[m.grounding_status].label}
                          </Badge>
                        )}
                        {m.incomplete_analysis && (
                          <Badge variant="warning">Partial review</Badge>
                        )}
                        {m.context_truncated && (
                          <Badge variant="outline">Truncated context</Badge>
                        )}
                      </div>

                      {m.citations && m.citations.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {m.citations.map((c, idx) => (
                            <button
                              key={`${c.clause_id || ''}-${c.finding_id || ''}-${idx}`}
                              type="button"
                              onClick={() => onSelectCitation(c)}
                              title={c.quote || undefined}
                              className="inline-flex items-center gap-1 rounded-md border border-indigo-200/80 bg-primary-subtle/70 px-2 py-0.5 text-[11px] font-medium text-indigo-700 transition-colors hover:bg-indigo-100"
                            >
                              <span className="truncate max-w-[210px]">
                                {c.label || (c.section_number ? `Section ${c.section_number}` : c.finding_id || c.clause_id)}
                              </span>
                              <ArrowUpRight className="h-3 w-3 shrink-0" />
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))
          )}

          {loading && (
            <div className="flex items-center gap-2 rounded-xl border border-border bg-surface px-3.5 py-2.5 text-[12px] text-text-muted w-fit shadow-sm">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
              Checking review evidence...
            </div>
          )}

          {!loading && messages.length > 0 && lastAssistantSuggestions && lastAssistantSuggestions.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {lastAssistantSuggestions.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => void sendQuestion(q)}
                  className="rounded-md border border-border bg-surface px-2 py-1 text-[11px] text-text-secondary hover:border-primary/40 hover:text-indigo-700"
                >
                  {q}
                </button>
              ))}
            </div>
          )}

          <div ref={bottomRef} />
        </div>

        {/* Sticky input area */}
        <div className="shrink-0 border-t border-border bg-surface p-3 space-y-2">
          <div className="flex items-end gap-2">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value.slice(0, 1000))}
              onKeyDown={handleKeyDown}
              placeholder="Ask about clauses, risks, or policy rules..."
              rows={2}
              disabled={loading}
              className="flex-1 resize-none rounded-lg border border-border bg-background/60 px-3 py-2 text-[12.5px] text-foreground placeholder:text-text-muted focus:border-primary focus:bg-surface focus:outline-none focus:ring-2 focus:ring-primary/15"
            />
            <Button
              size="icon"
              onClick={() => void sendQuestion(input)}
              disabled={loading || !input.trim()}
              aria-label="Send question"
              className="h-9 w-9 shrink-0"
            >
              {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
            </Button>
          </div>
          <div className="flex items-center justify-between gap-2 text-[10.5px] text-text-muted">
            <span>AI-generated explanations. Verify against source clauses.</span>
            {messages.length > 0 && (
              <button
                type="button"
                onClick={() => setMessages([])}
                className="inline-flex items-center gap-1 shrink-0 hover:text-foreground"
              >
                <Trash2 className="h-3 w-3" />
                Clear
              </button>
            )}
          </div>
        </div>
      </div>
    </Drawer>
  );
}
