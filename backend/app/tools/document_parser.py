"""Document ingestion, parsing, and deterministic clause segmentation tool."""

from io import BytesIO
from pathlib import Path
import hashlib
import re
from typing import List, Optional, Tuple
import uuid

from docx import Document as DocxDocument

from app.models.contract import DocumentParseResult, ParsedSection, SourceType

SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".docx"}


class DocumentParseError(ValueError):
    """Raised when uploaded or pasted contract content cannot be parsed safely."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


# Heading patterns matched at the start of a line.
# Designed NOT to match currency amounts ($100.00), decimals (2.5%), or dates (12.30.2026).
_HEADING_PATTERNS = [
    # "ARTICLE V - Term" or "ARTICLE IV. Liability"
    re.compile(
        r"^(?P<num>ARTICLE\s+(?:[IVXLCDM]+|\d+))\s*[.:\-–—]?\s*(?P<title>[A-Z][^\n]{1,90})$",
        re.IGNORECASE | re.MULTILINE,
    ),
    # "Section 3. Liability" or "Section 4.1 Payment Obligations"
    re.compile(
        r"^(?P<num>Section\s+\d+(?:\.\d+)*)\s*[.:\-–—]?\s+(?P<title>[A-Z][A-Za-z0-9 ,&/'()\-]{1,90}?)(?:\.(?:\s|$)|\s*$)",
        re.IGNORECASE | re.MULTILINE,
    ),
    # "1. Term and Termination." or "4.1 Payment Obligations"
    # Require letter after whitespace and disallow decimal-continuation or currency symbols.
    re.compile(
        r"^(?P<num>\d+(?:\.\d+)*)(?:\.)?\s+(?P<title>[A-Z][A-Za-z][A-Za-z0-9 ,&/'()\-]{1,80}?)(?:\.(?=\s|$)|\s*$)",
        re.MULTILINE,
    ),
]


def _extract_title(text: str, filename: Optional[str]) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if len(stripped) <= 120 and not re.match(r"^\d+\.", stripped):
            return stripped
        break
    if filename:
        return Path(filename).stem.replace("_", " ").replace("-", " ").title()
    return "Contract Agreement"


def _normalize_line_endings(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def _extract_pdf_text_with_pypdf(data: bytes) -> Tuple[str, List[str]]:
    from pypdf import PdfReader

    warnings: List[str] = []
    try:
        reader = PdfReader(BytesIO(data))
    except Exception:
        raise DocumentParseError(
            "UNREADABLE_PDF",
            "Unable to open PDF file. Ensure the file is a valid, unencrypted PDF.",
            status_code=400,
        ) from None

    if reader.is_encrypted:
        raise DocumentParseError(
            "ENCRYPTED_PDF",
            "Encrypted PDF files are not supported. Upload an unlocked copy.",
            status_code=400,
        )

    pages: List[str] = [(page.extract_text() or "") for page in reader.pages]
    combined = _normalize_line_endings("\n\n".join(p.strip() for p in pages if p.strip()))
    if not combined.strip():
        raise DocumentParseError(
            "OCR_REQUIRED",
            "This PDF contains no extractable text. OCR is required and is currently unsupported.",
            status_code=422,
        )
    if len(pages) > 1 and any(not p.strip() for p in pages):
        warnings.append("One or more PDF pages contained no extractable text.")
    return combined, warnings


def _extract_pdf_text(data: bytes) -> Tuple[str, List[str]]:
    try:
        import fitz  # PyMuPDF (preferred when native runtime DLLs are available)
    except (ImportError, OSError):
        return _extract_pdf_text_with_pypdf(data)

    warnings: List[str] = []
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception:
        raise DocumentParseError(
            "UNREADABLE_PDF",
            "Unable to open PDF file. Ensure the file is a valid, unencrypted PDF.",
            status_code=400,
        ) from None

    try:
        if doc.is_encrypted:
            raise DocumentParseError(
                "ENCRYPTED_PDF",
                "Encrypted PDF files are not supported. Upload an unlocked copy.",
                status_code=400,
            )
        pages: List[str] = []
        for page in doc:
            pages.append(page.get_text("text") or "")
        combined = _normalize_line_endings("\n\n".join(p.strip() for p in pages if p.strip()))
        if not combined.strip():
            raise DocumentParseError(
                "OCR_REQUIRED",
                "This PDF contains no extractable text. OCR is required and is currently unsupported.",
                status_code=422,
            )
        if len(pages) > 1 and any(not p.strip() for p in pages):
            warnings.append("One or more PDF pages contained no extractable text.")
        return combined, warnings
    finally:
        doc.close()


def _extract_docx_text(data: bytes) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    try:
        doc = DocxDocument(BytesIO(data))
    except Exception:
        raise DocumentParseError(
            "UNREADABLE_DOCX",
            "Unable to open DOCX file. Ensure the file is a valid .docx document.",
            status_code=400,
        ) from None

    parts: List[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())

    # Include table rows cleanly where present.
    table_count = 0
    for table in doc.tables:
        table_count += 1
        row_lines: List[str] = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                row_lines.append(" | ".join(cells))
        if row_lines:
            parts.append("\n".join(row_lines))

    if table_count > 0:
        warnings.append(f"Extracted text from {table_count} embedded DOCX table(s).")

    combined = _normalize_line_endings("\n\n".join(parts))
    if not combined.strip():
        raise DocumentParseError(
            "EMPTY_DOCUMENT",
            "The uploaded DOCX document contains no readable text.",
            status_code=400,
        )
    return combined, warnings


def _clean_section_number(raw_num: str) -> str:
    return re.sub(r"\s+", " ", raw_num.strip()).rstrip(".")


def segment_contract_text(text: str) -> Tuple[List[ParsedSection], List[str]]:
    """Deterministically segment contract text while preserving exact original offsets."""
    warnings: List[str] = []
    candidates: List[Tuple[int, int, str, str]] = []
    seen_starts: set[int] = set()

    for pattern in _HEADING_PATTERNS:
        for match in pattern.finditer(text):
            start = match.start()
            if start in seen_starts:
                continue
            raw_num = _clean_section_number(match.group("num"))
            raw_title = match.group("title").strip().rstrip(".")
            # Extra safety: skip date-like or currency-like lines (e.g., "12.30.2026 ...")
            if re.match(r"^\d{1,2}\.\d{1,2}\.\d{2,4}$", raw_num):
                continue
            # Avoid matching lines that overlap an already matched heading.
            if any(start >= s and start < e for s, e, _, _ in candidates):
                continue
            seen_starts.add(start)
            candidates.append((start, match.end(), raw_num, raw_title))

    candidates.sort(key=lambda item: item[0])

    # Remove nested overlapping matches
    filtered: List[Tuple[int, int, str, str]] = []
    for item in candidates:
        if filtered and item[0] < filtered[-1][1]:
            continue
        filtered.append(item)

    sections: List[ParsedSection] = []
    if filtered:
        # Preserve preamble before the first numbered heading if meaningful.
        first_start = filtered[0][0]
        if first_start > 0:
            preamble_raw = text[:first_start]
            if preamble_raw.strip():
                lpad = len(preamble_raw) - len(preamble_raw.lstrip())
                rpad = len(preamble_raw) - len(preamble_raw.rstrip())
                p_start = lpad
                p_end = first_start - rpad
                sections.append(
                    ParsedSection(
                        clause_id="C000",
                        section_number=None,
                        heading="Preamble",
                        original_text=text[p_start:p_end],
                        start_offset=p_start,
                        end_offset=p_end,
                        segmentation_method="preamble",
                    )
                )

        for idx, (start, _hdr_end, sec_num, title) in enumerate(filtered, start=1):
            next_start = filtered[idx][0] if idx < len(filtered) else len(text)
            segment_raw = text[start:next_start]
            rpad = len(segment_raw) - len(segment_raw.rstrip())
            seg_end = max(start, next_start - rpad)
            sections.append(
                ParsedSection(
                    clause_id=f"C{idx:03d}",
                    section_number=sec_num,
                    heading=title,
                    original_text=text[start:seg_end],
                    start_offset=start,
                    end_offset=seg_end,
                    segmentation_method="heading",
                )
            )
        return sections, warnings

    # Fallback: safe paragraph segmentation when headings cannot be identified.
    warnings.append(
        "No conventional numbered headings detected; used paragraph fallback segmentation."
    )
    cursor = 0
    para_idx = 0
    for block in re.split(r"(\n\s*\n)", text):
        block_len = len(block)
        if block.strip():
            para_idx += 1
            lpad = len(block) - len(block.lstrip())
            rpad = len(block) - len(block.rstrip())
            p_start = cursor + lpad
            p_end = cursor + block_len - rpad
            snippet = text[p_start:p_end]
            heading = snippet.splitlines()[0][:60].strip()
            sections.append(
                ParsedSection(
                    clause_id=f"C{para_idx:03d}",
                    section_number=None,
                    heading=heading or f"Paragraph {para_idx}",
                    original_text=snippet,
                    start_offset=p_start,
                    end_offset=p_end,
                    segmentation_method="paragraph_fallback",
                )
            )
        cursor += block_len
    return sections, warnings


def parse_text_document(
    text: str,
    *,
    title: Optional[str] = None,
    filename: Optional[str] = None,
    source_type: SourceType = SourceType.TEXT,
    document_id: Optional[str] = None,
    extra_warnings: Optional[List[str]] = None,
) -> DocumentParseResult:
    """Parse raw text into a DocumentParseResult with verified original offsets."""
    normalized = _normalize_line_endings(text)
    if not normalized.strip():
        raise DocumentParseError(
            "EMPTY_CONTRACT",
            "Contract text cannot be empty.",
            status_code=400,
        )

    doc_id = document_id or f"doc-{uuid.uuid4().hex[:12]}"
    resolved_title = (title or "").strip() or _extract_title(normalized, filename)
    sections, seg_warnings = segment_contract_text(normalized)
    warnings = list(extra_warnings or []) + seg_warnings
    content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    return DocumentParseResult(
        document_id=doc_id,
        title=resolved_title,
        filename=filename,
        extracted_text=normalized,
        source_type=source_type,
        character_count=len(normalized),
        content_hash=content_hash,
        parsed_sections=sections,
        extraction_warnings=warnings,
    )


def parse_uploaded_file(
    filename: str,
    data: bytes,
    *,
    max_upload_size_mb: int = 10,
) -> DocumentParseResult:
    """Validate and parse an uploaded TXT, PDF, or DOCX contract file."""
    if not filename:
        raise DocumentParseError(
            "MISSING_FILENAME", "Uploaded file must include a filename.", status_code=400
        )

    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocumentParseError(
            "UNSUPPORTED_FORMAT",
            f"Unsupported file format '{ext or 'unknown'}'. Supported formats: .txt, .pdf, .docx.",
            status_code=415,
        )

    max_bytes = max_upload_size_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise DocumentParseError(
            "FILE_TOO_LARGE",
            f"Uploaded file exceeds the maximum allowed size of {max_upload_size_mb} MB.",
            status_code=413,
        )

    if len(data) == 0:
        raise DocumentParseError(
            "EMPTY_FILE", "Uploaded file is empty.", status_code=400
        )

    if ext == ".txt":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1", errors="replace")
        return parse_text_document(
            text,
            filename=Path(filename).name,
            source_type=SourceType.TEXT,
        )

    if ext == ".pdf":
        text, warnings = _extract_pdf_text(data)
        return parse_text_document(
            text,
            filename=Path(filename).name,
            source_type=SourceType.PDF,
            extra_warnings=warnings,
        )

    text, warnings = _extract_docx_text(data)
    return parse_text_document(
        text,
        filename=Path(filename).name,
        source_type=SourceType.DOCX,
        extra_warnings=warnings,
    )
