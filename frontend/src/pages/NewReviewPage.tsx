import { useRef, useState, type DragEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  BookOpen,
  FileText,
  Loader2,
  Play,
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
    <div className="space-y-6">
      <div className="flex flex-col gap-1.5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-[22px] font-semibold tracking-tight text-foreground">
            Review a contract
          </h1>
          <p className="text-[13.5px] text-text-secondary">
            Compare a vendor agreement against your procurement playbook and identify changes requiring attention.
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
            <FileText className="h-3.5 w-3.5" />
          )}
          Load sample agreement
        </Button>
      </div>

      {!backendConnected && (
        <div className="flex items-start gap-2.5 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-[13px] text-[#B91C1C]">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Backend API is unreachable. Start the FastAPI server on port 8000 and refresh this page.</span>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
        {/* LEFT: Contract Input */}
        <section className="rounded-lg border border-border bg-surface shadow-[0_1px_2px_rgba(0,0,0,0.03)] overflow-hidden">
          <div className="flex items-center justify-between border-b border-border px-4">
            <div className="flex items-center gap-1" role="tablist" aria-label="Contract input method">
              <button
                type="button"
                role="tab"
                aria-selected={tab === 'upload'}
                onClick={() => setTab('upload')}
                className={cn(
                  'border-b-2 px-3 py-2.5 text-[13px] font-medium transition-colors',
                  tab === 'upload'
                    ? 'border-primary text-indigo-700'
                    : 'border-transparent text-text-secondary hover:text-foreground',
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
                  'border-b-2 px-3 py-2.5 text-[13px] font-medium transition-colors',
                  tab === 'paste'
                    ? 'border-primary text-indigo-700'
                    : 'border-transparent text-text-secondary hover:text-foreground',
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

          <div className="p-5 space-y-4">
            {error && (
              <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3.5 py-2.5 text-[12.5px] text-[#B91C1C]">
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
                  'flex flex-col items-center justify-center rounded-md border border-dashed px-6 py-12 text-center transition-colors',
                  dragActive
                    ? 'border-primary bg-primary-subtle/60'
                    : 'border-border-strong bg-background/60 hover:bg-background',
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
                    <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-md border border-border bg-surface text-text-secondary">
                      <UploadCloud className="h-5 w-5" />
                    </div>
                    <p className="text-[13.5px] font-medium text-foreground">
                      Drop your contract here, or{' '}
                      <button
                        type="button"
                        onClick={() => fileInputRef.current?.click()}
                        className="text-primary hover:underline font-semibold"
                      >
                        browse files
                      </button>
                    </p>
                    <p className="mt-1 text-[12px] text-text-muted">
                      Supports PDF, DOCX, and TXT up to 10 MB
                    </p>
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
                  rows={14}
                  className="w-full resize-y rounded-md border border-border bg-surface p-3.5 font-serif text-[13.5px] leading-relaxed text-foreground placeholder:font-sans placeholder:text-text-muted focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/15"
                />
                <div className="flex items-center justify-between text-[11.5px] text-text-muted">
                  <span>Plain text treated strictly as untrusted document input</span>
                  <span className="font-mono">{pastedText.length.toLocaleString()} chars</span>
                </div>
              </div>
            )}

            {parsedDoc && (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-background px-3.5 py-2.5">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <FileText className="h-4 w-4 text-primary shrink-0" />
                    <div className="min-w-0">
                      <p className="text-[13px] font-medium text-foreground truncate">
                        {parsedDoc.title}
                      </p>
                      <p className="text-[11.5px] text-text-muted truncate">
                        {parsedDoc.filename || 'Pasted / Sample Agreement'}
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
                  <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] text-[#92400E]">
                    {parsedDoc.extraction_warnings.join(' ')}
                  </div>
                )}

                <div className="flex flex-wrap gap-1.5">
                  {parsedDoc.parsed_sections
                    .filter((s) => s.section_number)
                    .map((sec) => (
                      <span
                        key={sec.clause_id}
                        className="rounded-[5px] border border-border bg-surface px-2 py-0.5 text-[11px] text-text-secondary"
                      >
                        <span className="font-mono text-text-muted mr-1">{sec.section_number}.</span>
                        {sec.heading}
                      </span>
                    ))}
                </div>

                <div className="max-h-[340px] overflow-y-auto pane-scroll rounded-md border border-border bg-surface p-5 font-serif text-[13.5px] leading-[1.65] text-foreground whitespace-pre-wrap">
                  {parsedDoc.extracted_text}
                </div>
              </div>
            )}
          </div>
        </section>

        {/* RIGHT: Review Configuration */}
        <aside className="flex flex-col gap-4">
          <div className="rounded-lg border border-border bg-surface p-5 shadow-[0_1px_2px_rgba(0,0,0,0.03)] space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div className="space-y-0.5">
                <div className="flex items-center gap-1.5">
                  <BookOpen className="h-4 w-4 text-primary" />
                  <h2 className="text-[13.5px] font-semibold text-foreground">
                    Active Playbook
                  </h2>
                </div>
                <p className="text-[12px] text-text-muted">
                  {playbookLoading
                    ? 'Loading policy rules...'
                    : activePlaybook?.name || 'Unavailable'}
                </p>
              </div>
              {isCustomPlaybook && <Badge variant="default">Session edits</Badge>}
            </div>

            {activePlaybook && (
              <>
                <div className="flex items-center justify-between border-y border-border py-2.5 text-[12.5px]">
                  <span className="text-text-secondary">Enabled rules</span>
                  <span className="font-mono font-semibold text-foreground">
                    {enabledRules.length} / {activePlaybook.rules.length}
                  </span>
                </div>

                <ul className="space-y-1.5">
                  {activePlaybook.rules.map((rule) => (
                    <li
                      key={rule.id}
                      className={cn(
                        'flex items-center justify-between gap-2 rounded-[5px] px-2 py-1 text-[12px]',
                        rule.enabled ? 'text-foreground' : 'text-text-muted line-through opacity-60',
                      )}
                    >
                      <span className="truncate">{rule.category}</span>
                      <span className="font-mono text-[10.5px] text-text-muted shrink-0">
                        {rule.id}
                      </span>
                    </li>
                  ))}
                </ul>

                <Link
                  to="/playbook"
                  className="inline-flex text-[12.5px] font-medium text-primary hover:underline"
                >
                  View or edit playbook →
                </Link>
              </>
            )}
          </div>

          <div className="rounded-lg border border-border bg-surface p-5 shadow-[0_1px_2px_rgba(0,0,0,0.03)] space-y-3.5">
            <h2 className="text-[13.5px] font-semibold text-foreground">
              Review Settings
            </h2>

            <label className="flex items-start gap-2.5 cursor-pointer text-[12.5px]">
              <input
                type="checkbox"
                checked={options.generate_redlines}
                onChange={(e) =>
                  setOptions((o) => ({ ...o, generate_redlines: e.target.checked }))
                }
                className="mt-0.5 h-3.5 w-3.5 rounded border-border-strong text-primary accent-[#4F46E5]"
              />
              <span>
                <span className="font-medium text-foreground">Generate replacement language</span>
                <span className="block text-[11.5px] text-text-muted">
                  Validated against source spans and policy thresholds
                </span>
              </span>
            </label>

            <label className="flex items-start gap-2.5 cursor-pointer text-[12.5px]">
              <input
                type="checkbox"
                checked={options.include_outside_playbook}
                onChange={(e) =>
                  setOptions((o) => ({ ...o, include_outside_playbook: e.target.checked }))
                }
                className="mt-0.5 h-3.5 w-3.5 rounded border-border-strong text-primary accent-[#4F46E5]"
              />
              <span>
                <span className="font-medium text-foreground">Include advisory observations</span>
                <span className="block text-[11.5px] text-text-muted">
                  Kept separate from binding playbook violations
                </span>
              </span>
            </label>

            <div className="pt-2">
              <Button
                size="lg"
                className="w-full"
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
                    <Play className="h-4 w-4" />
                    Run AI review
                  </>
                )}
              </Button>
              {!hasValidInput && (
                <p className="mt-2 text-center text-[11.5px] text-text-muted">
                  Upload a file, paste text, or load the sample agreement to start.
                </p>
              )}
            </div>

            <div className="flex items-start gap-2 rounded-md border border-border bg-background px-3 py-2 text-[11.5px] text-text-secondary">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-text-muted" />
              <span>
                AI suggestions require human review and do not constitute legal advice.
                {health?.semantic_fallback_configured ? (
                  <span className="mt-1 block text-[11px] text-text-muted">
                    If the primary provider is unavailable, minimal contract context may be processed by the configured secondary provider (
                    <span className="font-mono">
                      {health.secondary_provider || 'groq'} / {health.secondary_model}
                    </span>
                    ).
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
