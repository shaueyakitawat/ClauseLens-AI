import { useRef, useState, type DragEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  BookOpen,
  FileText,
  FileUp,
  Loader2,
  ScanText,
  ShieldAlert,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  createReview,
  extractApiError,
  fetchSampleContract,
  parseContractText,
  uploadDocumentFile,
} from '@/services/api';
import type { DocumentParseResult, HealthResponse, Playbook, ReviewOptions } from '@/types/api';
import { formatFileSize, loadSessionPlaybook } from '@/utils/format';
import { cn } from '@/utils/cn';

interface NewReviewPageProps {
  defaultPlaybook: Playbook | null;
  playbookLoading: boolean;
  backendConnected: boolean;
  health?: HealthResponse | null;
}

export function NewReviewPage({
  defaultPlaybook,
  playbookLoading,
  backendConnected,
  health,
}: NewReviewPageProps) {
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const sessionCustom = loadSessionPlaybook<Playbook>();
  const activePlaybook = sessionCustom || defaultPlaybook;
  const isCustomPlaybook = Boolean(sessionCustom);

  const [tab, setTab] = useState<'upload' | 'paste'>('upload');
  const [dragActive, setDragActive] = useState(false);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [parsedDoc, setParsedDoc] = useState<DocumentParseResult | null>(null);
  const [pastedText, setPastedText] = useState('');
  const [uploading, setUploading] = useState(false);
  const [sampleLoading, setSampleLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [options, setOptions] = useState<ReviewOptions>({
    include_outside_playbook: true,
    generate_redlines: true,
    strict_evidence_validation: true,
  });

  const handleFile = async (file: File) => {
    setError(null);
    setSelectedFile(file);
    setParsedDoc(null);
    setUploading(true);
    try {
      const result = await uploadDocumentFile(file);
      setParsedDoc(result);
    } catch (err) {
      setError(extractApiError(err));
      setSelectedFile(null);
    } finally {
      setUploading(false);
    }
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    const file = e.dataTransfer.files?.[0];
    if (file) void handleFile(file);
  };

  const handleLoadSample = async () => {
    setError(null);
    setSampleLoading(true);
    try {
      const sample = await fetchSampleContract();
      const parsed = await parseContractText(sample.contract_text, sample.title);
      setParsedDoc(parsed);
      setPastedText(sample.contract_text);
      setSelectedFile(null);
    } catch (err) {
      setError(extractApiError(err));
    } finally {
      setSampleLoading(false);
    }
  };

  const clearDocument = () => {
    setSelectedFile(null);
    setParsedDoc(null);
    setPastedText('');
    setError(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const enabledRules = activePlaybook?.rules.filter((r) => r.enabled) ?? [];
  const hasValidInput =
    (parsedDoc !== null && parsedDoc.extracted_text.trim().length > 0) ||
    (tab === 'paste' && pastedText.trim().length > 0);
  const canSubmit = backendConnected && hasValidInput && enabledRules.length > 0 && !submitting && !uploading;

  const handleRunReview = async () => {
    if (!canSubmit) return;
    setError(null);
    setSubmitting(true);
    try {
      const accepted = await createReview({
        document_id: parsedDoc?.document_id,
        contract_text: parsedDoc ? undefined : pastedText,
        playbook: isCustomPlaybook && activePlaybook ? activePlaybook : undefined,
        review_options: options,
      });
      navigate(`/review/${accepted.review_id}`);
    } catch (err) {
      setError(extractApiError(err));
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-[22px] font-semibold tracking-[-0.02em] text-foreground">
            Review a contract
          </h1>
          <p className="text-[13px] text-text-muted">
            Identify policy deviations, verify evidence and prepare review-ready amendments.
          </p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void handleLoadSample()}
          disabled={sampleLoading || !backendConnected}
          className="self-start sm:self-auto"
        >
          {sampleLoading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <FileText className="h-3.5 w-3.5 text-primary" />
          )}
          Load sample agreement
        </Button>
      </div>

      {!backendConnected && (
        <div className="flex items-start gap-2.5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-[#BE123C]">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Backend API is unreachable. Start the FastAPI server on port 8000 and refresh this page.</span>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_356px] items-start">
        {/* LEFT: Contract Input */}
        <section className="rounded-xl border border-border bg-surface shadow-card overflow-hidden">
          <div className="flex items-center justify-between border-b border-border bg-slate-50/50 px-4">
            <div className="flex items-center gap-1" role="tablist" aria-label="Contract input method">
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'upload'}
                onClick={() => setTab('upload')}
                className={cn(
                  'border-b-2 px-3 py-2.5 text-[12.5px] font-medium transition-colors duration-150',
                  tab === 'upload'
                    ? 'border-primary text-indigo-700'
                    : 'border-transparent text-text-muted hover:text-foreground',
                )}
              >
                Upload document
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'paste'}
                onClick={() => setTab('paste')}
                className={cn(
                  'border-b-2 px-3 py-2.5 text-[12.5px] font-medium transition-colors duration-150',
                  tab === 'paste'
                    ? 'border-primary text-indigo-700'
                    : 'border-transparent text-text-muted hover:text-foreground',
                )}
              >
                Paste text
              </button>
            </div>
            {(parsedDoc || pastedText) && (
              <Button variant="ghost" size="xs" onClick={clearDocument}>
                <Trash2 className="h-3.5 w-3.5" />
                Clear
              </Button>
            )}
          </div>

          <div className="p-4 sm:p-5 space-y-3.5">
            {error && (
              <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-[12.5px] text-[#BE123C]">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {tab === 'upload' && !parsedDoc && (
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragActive(true);
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={onDrop}
                className={cn(
                  'flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-12 text-center transition-all duration-150',
                  dragActive
                    ? 'border-primary bg-indigo-50/80 shadow-[inset_0_0_0_1px_rgba(79,70,229,0.2)]'
                    : 'border-indigo-200/90 bg-indigo-50/35 hover:border-indigo-300 hover:bg-indigo-50/55',
                )}
              >
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.docx,.txt"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) void handleFile(file);
                  }}
                />
                {uploading ? (
                  <div className="flex flex-col items-center gap-2">
                    <Loader2 className="h-6 w-6 animate-spin text-primary" />
                    <p className="text-[13px] font-medium text-foreground">
                      Extracting text from {selectedFile?.name}...
                    </p>
                    <p className="text-[12px] text-text-muted">
                      Preserving section order and source offsets
                    </p>
                  </div>
                ) : (
                  <>
                    <div className="relative mb-3.5 flex h-12 w-12 items-center justify-center rounded-xl border border-indigo-200/80 bg-surface shadow-sm text-primary">
                      <FileUp className="h-5 w-5" />
                      <span className="absolute -bottom-1 -right-1 flex h-5 w-5 items-center justify-center rounded-full border border-indigo-200 bg-indigo-50 text-indigo-700 shadow-sm">
                        <UploadCloud className="h-3 w-3" />
                      </span>
                    </div>
                    <p className="text-[14px] font-medium text-foreground">
                      Drop your contract here, or{' '}
                      <button
                        type="button"
                        onClick={() => fileInputRef.current?.click()}
                        className="font-semibold text-primary hover:text-primary-dark hover:underline"
                      >
                        browse files
                      </button>
                    </p>
                    <p className="mt-1 text-[12px] text-text-muted">
                      Text is extracted securely with exact source offsets preserved.
                    </p>
                    <div className="mt-3.5 flex flex-wrap items-center justify-center gap-1.5">
                      {['PDF', 'DOCX', 'TXT', 'Up to 10 MB'].map((fmt) => (
                        <span
                          key={fmt}
                          className="rounded-md border border-indigo-200/70 bg-white/90 px-2 py-0.5 font-mono text-[10.5px] font-medium text-slate-600"
                        >
                          {fmt}
                        </span>
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}

            {tab === 'paste' && !parsedDoc && (
              <div className="space-y-2">
                <textarea
                  value={pastedText}
                  onChange={(e) => setPastedText(e.target.value)}
                  placeholder="Paste the full counterparty contract text here..."
                  rows={12}
                  className="w-full resize-y rounded-lg border border-border bg-surface p-3.5 font-serif text-[13.5px] leading-relaxed text-foreground placeholder:font-sans placeholder:text-text-muted focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/15"
                />
                <div className="flex items-center justify-between text-[11.5px] text-text-muted">
                  <span>Plain text treated strictly as untrusted document input</span>
                  <span className="font-mono">{pastedText.length.toLocaleString()} chars</span>
                </div>
              </div>
            )}

            {parsedDoc && (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-200/70 bg-indigo-50/40 px-3.5 py-2.5">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-indigo-200 bg-surface text-primary">
                      <FileText className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <p className="text-[13px] font-semibold text-foreground truncate">
                        {parsedDoc.title}
                      </p>
                      <p className="text-[11.5px] text-text-muted truncate">
                        {parsedDoc.filename || 'Sample / Pasted Agreement'}
                        {selectedFile ? ` · ${formatFileSize(selectedFile.size)}` : ''}
                        {' · '}
                        {parsedDoc.character_count.toLocaleString()} chars
                        {' · '}
                        {parsedDoc.parsed_sections.filter((s) => s.section_number).length || parsedDoc.parsed_sections.length} sections
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="success">Ready</Badge>
                    <Button variant="secondary" size="xs" onClick={clearDocument}>
                      Replace
                    </Button>
                  </div>
                </div>

                {parsedDoc.extraction_warnings.length > 0 && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] text-[#92400E]">
                    {parsedDoc.extraction_warnings.join(' ')}
                  </div>
                )}

                <div className="flex flex-wrap gap-1.5">
                  {parsedDoc.parsed_sections
                    .filter((s) => s.section_number)
                    .map((sec) => (
                      <span
                        key={sec.clause_id}
                        className="rounded-md border border-border bg-slate-50 px-2 py-0.5 text-[11px] text-text-secondary"
                      >
                        <span className="font-mono text-text-muted mr-1">{sec.section_number}.</span>
                        {sec.heading}
                      </span>
                    ))}
                </div>

                <div className="max-h-[300px] overflow-y-auto pane-scroll rounded-lg border border-border bg-surface p-5 font-serif text-[13.5px] leading-[1.68] text-foreground whitespace-pre-wrap shadow-[inset_0_1px_2px_rgba(15,23,42,0.03)]">
                  {parsedDoc.extracted_text}
                </div>
              </div>
            )}
          </div>
        </section>

        {/* RIGHT: Review Configuration (compact so Run AI Review fits at 1366x768) */}
        <aside className="flex flex-col gap-3">
          <div className="rounded-xl border border-border bg-surface p-4 shadow-card space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div className="space-y-0.5 min-w-0">
                <div className="flex items-center gap-1.5">
                  <BookOpen className="h-3.5 w-3.5 text-primary shrink-0" />
                  <h2 className="text-[13px] font-semibold text-foreground">
                    Active Playbook
                  </h2>
                </div>
                <p className="text-[11.5px] text-text-muted truncate">
                  {playbookLoading
                    ? 'Loading policy rules...'
                    : activePlaybook?.name || 'Unavailable'}
                </p>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {isCustomPlaybook && <Badge variant="default">Edited</Badge>}
                {activePlaybook && (
                  <span className="rounded-md border border-border bg-slate-50 px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-foreground">
                    {enabledRules.length}/{activePlaybook.rules.length}
                  </span>
                )}
              </div>
            </div>

            {activePlaybook && (
              <>
                <ul className="grid grid-cols-1 gap-1 border-y border-border py-2">
                  {activePlaybook.rules.map((rule) => (
                    <li
                      key={rule.id}
                      className={cn(
                        'flex items-center justify-between gap-2 rounded-[5px] px-1.5 py-0.5 text-[11.5px]',
                        rule.enabled ? 'text-foreground' : 'text-text-muted line-through opacity-55',
                      )}
                    >
                      <span className="truncate">{rule.category}</span>
                      <span className="font-mono text-[10px] text-text-muted shrink-0">
                        {rule.id}
                      </span>
                    </li>
                  ))}
                </ul>

                <Link
                  to="/playbook"
                  className="inline-flex text-[12px] font-medium text-primary hover:text-primary-dark hover:underline"
                >
                  View or edit playbook →
                </Link>
              </>
            )}
          </div>

          <div className="rounded-xl border border-border bg-surface p-4 shadow-card space-y-2.5">
            <h2 className="text-[13px] font-semibold text-foreground">
              Review Preferences
            </h2>

            <label className="flex items-start gap-2 cursor-pointer text-[12px]">
              <input
                type="checkbox"
                checked={options.generate_redlines}
                onChange={(e) =>
                  setOptions((o) => ({ ...o, generate_redlines: e.target.checked }))
                }
                className="mt-0.5 h-3.5 w-3.5 rounded border-border-strong accent-[#4F46E5]"
              />
              <span>
                <span className="font-medium text-foreground">Generate replacement language</span>
                <span className="block text-[11px] text-text-muted">
                  Validated against source spans and thresholds
                </span>
              </span>
            </label>

            <label className="flex items-start gap-2 cursor-pointer text-[12px]">
              <input
                type="checkbox"
                checked={options.include_outside_playbook}
                onChange={(e) =>
                  setOptions((o) => ({ ...o, include_outside_playbook: e.target.checked }))
                }
                className="mt-0.5 h-3.5 w-3.5 rounded border-border-strong accent-[#4F46E5]"
              />
              <span>
                <span className="font-medium text-foreground">Include advisory observations</span>
                <span className="block text-[11px] text-text-muted">
                  Kept separate from binding policy violations
                </span>
              </span>
            </label>

            <div className="pt-1.5">
              <Button
                variant="gradient"
                size="lg"
                className="w-full h-10 text-[13.5px] font-semibold tracking-[-0.01em]"
                onClick={() => void handleRunReview()}
                disabled={!canSubmit}
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Starting review...
                  </>
                ) : (
                  <>
                    <ScanText className="h-4 w-4" />
                    Run AI Review
                  </>
                )}
              </Button>
              {!hasValidInput && (
                <p className="mt-1.5 text-center text-[11px] text-text-muted">
                  Upload, paste, or load the sample agreement to start.
                </p>
              )}
            </div>

            <div className="flex items-start gap-2 rounded-lg border border-border/80 bg-slate-50/80 px-2.5 py-2 text-[10.5px] leading-snug text-text-muted">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-text-muted" />
              <span>
                AI suggestions require human review and do not constitute legal advice.
                {health?.semantic_fallback_configured ? (
                  <span className="mt-0.5 block">
                    Fallback provider:{' '}
                    <span className="font-mono text-text-secondary">
                      {health.secondary_provider || 'groq'} / {health.secondary_model}
                    </span>{' '}
                    if primary is unavailable.
                  </span>
                ) : null}
              </span>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
