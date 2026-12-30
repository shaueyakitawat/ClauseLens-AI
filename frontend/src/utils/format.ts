/**
 * Convert a Python Unicode code-point offset into a JavaScript UTF-16 code-unit index.
 * Handles supplementary plane characters (> U+FFFF) accurately so inline highlights never drift.
 */
export function codePointOffsetToUtf16(text: string, cpOffset: number): number {
  if (cpOffset <= 0) return 0;
  let cpIndex = 0;
  let utf16Index = 0;
  while (utf16Index < text.length && cpIndex < cpOffset) {
    const code = text.codePointAt(utf16Index)!;
    utf16Index += code > 0xffff ? 2 : 1;
    cpIndex += 1;
  }
  return utf16Index;
}

export function formatDuration(ms?: number | null): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s`;
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function humanizeLabel(value: string): string {
  return value
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

/** Browser-session custom playbook storage (versioned so stale v1 defaults don't linger). */
const CUSTOM_PLAYBOOK_KEY = 'clauselens_custom_playbook_v2';

export function saveSessionPlaybook(playbook: unknown): void {
  try {
    sessionStorage.setItem(CUSTOM_PLAYBOOK_KEY, JSON.stringify(playbook));
  } catch {
    // Ignore storage quota errors
  }
}

export function loadSessionPlaybook<T>(): T | null {
  try {
    const raw = sessionStorage.getItem(CUSTOM_PLAYBOOK_KEY);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export function clearSessionPlaybook(): void {
  try {
    sessionStorage.removeItem(CUSTOM_PLAYBOOK_KEY);
  } catch {
    // Ignore
  }
}
