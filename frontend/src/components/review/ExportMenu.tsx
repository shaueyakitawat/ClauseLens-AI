import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Download, FileJson, FileText, FileType, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { downloadReviewExport, extractApiError } from '@/services/api';

interface ExportMenuProps {
  reviewId: string;
  onError: (msg: string) => void;
  onSuccess: (msg: string) => void;
}

export function ExportMenu({ reviewId, onError, onSuccess }: ExportMenuProps) {
  const [open, setOpen] = useState(false);
  const [busyFormat, setBusyFormat] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  const triggerExport = async (format: 'docx' | 'json' | 'markdown') => {
    setBusyFormat(format);
    setOpen(false);
    try {
      const filename = await downloadReviewExport(reviewId, format);
      onSuccess(`Downloaded ${filename}`);
    } catch (err) {
      onError(extractApiError(err));
    } finally {
      setBusyFormat(null);
    }
  };

  return (
    <div ref={ref} className="relative">
      <Button
        variant="secondary"
        size="sm"
        onClick={() => setOpen((v) => !v)}
        disabled={Boolean(busyFormat)}
      >
        {busyFormat ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
        ) : (
          <Download className="h-3.5 w-3.5" />
        )}
        Export
        <ChevronDown className="h-3.5 w-3.5 text-text-muted" />
      </Button>

      {open && (
        <div
          role="menu"
          className="absolute right-0 z-40 mt-1.5 w-60 rounded-md border border-border bg-surface py-1 shadow-lg"
        >
          <button
            type="button"
            role="menuitem"
            onClick={() => void triggerExport('docx')}
            className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[12.5px] text-foreground hover:bg-slate-50"
          >
            <FileType className="h-4 w-4 text-primary shrink-0" />
            <div>
              <p className="font-medium">Reviewed Agreement (.docx)</p>
              <p className="text-[11px] text-text-muted">Accepted edits + review appendix</p>
            </div>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => void triggerExport('json')}
            className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[12.5px] text-foreground hover:bg-slate-50"
          >
            <FileJson className="h-4 w-4 text-text-secondary shrink-0" />
            <div>
              <p className="font-medium">Review Report (.json)</p>
              <p className="text-[11px] text-text-muted">Structured findings &amp; audit trail</p>
            </div>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => void triggerExport('markdown')}
            className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[12.5px] text-foreground hover:bg-slate-50"
          >
            <FileText className="h-4 w-4 text-text-secondary shrink-0" />
            <div>
              <p className="font-medium">Review Report (.md)</p>
              <p className="text-[11px] text-text-muted">Plain Markdown summary</p>
            </div>
          </button>
        </div>
      )}
    </div>
  );
}
