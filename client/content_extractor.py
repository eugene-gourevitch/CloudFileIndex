"""Local content extraction for various file types."""

import hashlib
from pathlib import Path
from typing import Optional, Tuple
import chardet


class ContentExtractor:
    """Extract text content from files for indexing."""

    # Text file extensions
    TEXT_EXTENSIONS = {
        '.txt', '.md', '.csv', '.log', '.json', '.xml', '.yaml', '.yml',
        '.ini', '.cfg', '.conf', '.rst', '.html', '.htm', '.css',
        '.py', '.js', '.ts', '.java', '.cpp', '.c', '.h', '.cs',
        '.go', '.rs', '.rb', '.php', '.swift', '.kt', '.scala',
        '.sh', '.bash', '.ps1', '.bat', '.cmd', '.sql'
    }

    def __init__(self, max_size: int = 10 * 1024 * 1024):
        self.max_size = max_size

    def extract(self, file_path: Path) -> Tuple[Optional[str], Optional[str]]:
        """
        Extract content from a file.

        Returns:
            Tuple of (content_preview, content_hash)
        """
        if not file_path.exists():
            return None, None

        # Skip large files
        if file_path.stat().st_size > self.max_size:
            return None, self._get_file_hash(file_path)

        ext = file_path.suffix.lower()

        try:
            if ext == '.pdf':
                content = self._extract_pdf(file_path)
            elif ext in ('.doc', '.docx'):
                content = self._extract_word(file_path)
            elif ext in ('.xls', '.xlsx'):
                content = self._extract_excel(file_path)
            elif ext in ('.ppt', '.pptx'):
                content = self._extract_powerpoint(file_path)
            elif ext in self.TEXT_EXTENSIONS:
                content = self._extract_text(file_path)
            else:
                content = None

            content_hash = self._get_file_hash(file_path)
            return content, content_hash

        except Exception as e:
            print(f"Error extracting {file_path}: {e}")
            return None, self._get_file_hash(file_path)

    def _extract_text(self, file_path: Path) -> Optional[str]:
        """Extract text from plain text files."""
        try:
            # Detect encoding
            with open(file_path, 'rb') as f:
                raw_data = f.read(10000)

            detected = chardet.detect(raw_data)
            encoding = detected.get('encoding', 'utf-8') or 'utf-8'

            with open(file_path, 'r', encoding=encoding, errors='replace') as f:
                return f.read()

        except Exception:
            return None

    def _extract_pdf(self, file_path: Path) -> Optional[str]:
        """Extract text from PDF files."""
        try:
            from PyPDF2 import PdfReader

            reader = PdfReader(str(file_path))
            text_parts = []

            for page in reader.pages[:50]:  # Limit pages
                text = page.extract_text()
                if text:
                    text_parts.append(text)

            return "\n\n".join(text_parts)

        except ImportError:
            return None
        except Exception:
            return None

    def _extract_word(self, file_path: Path) -> Optional[str]:
        """Extract text from Word documents."""
        try:
            from docx import Document

            doc = Document(str(file_path))
            text_parts = []

            for para in doc.paragraphs:
                if para.text.strip():
                    text_parts.append(para.text)

            # Also extract from tables
            for table in doc.tables:
                for row in table.rows:
                    for cell in row.cells:
                        if cell.text.strip():
                            text_parts.append(cell.text)

            return "\n".join(text_parts)

        except ImportError:
            return None
        except Exception:
            return None

    def _extract_excel(self, file_path: Path) -> Optional[str]:
        """Extract text from Excel files."""
        try:
            from openpyxl import load_workbook

            wb = load_workbook(str(file_path), read_only=True, data_only=True)
            text_parts = []

            for sheet in wb.worksheets[:10]:  # Limit sheets
                for row in sheet.iter_rows(max_row=1000, values_only=True):
                    row_text = " | ".join(str(cell) for cell in row if cell)
                    if row_text.strip():
                        text_parts.append(row_text)

            wb.close()
            return "\n".join(text_parts)

        except ImportError:
            return None
        except Exception:
            return None

    def _extract_powerpoint(self, file_path: Path) -> Optional[str]:
        """Extract text from PowerPoint files."""
        try:
            from pptx import Presentation

            prs = Presentation(str(file_path))
            text_parts = []

            for slide in prs.slides:
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text.strip():
                        text_parts.append(shape.text)

            return "\n\n".join(text_parts)

        except ImportError:
            return None
        except Exception:
            return None

    def _get_file_hash(self, file_path: Path) -> str:
        """Calculate SHA-256 hash of file."""
        sha256 = hashlib.sha256()

        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                sha256.update(chunk)

        return sha256.hexdigest()
