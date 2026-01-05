"""AI service for content analysis and embeddings using Claude."""

import json
from typing import Optional, Dict, Any, List
import anthropic

from ..core.config import get_settings

settings = get_settings()


class AIService:
    """Service for AI-powered content analysis."""

    ANALYSIS_PROMPT = """Analyze this document and extract structured metadata.

DOCUMENT INFO:
- Filename: {filename}
- Extension: {extension}
- Size: {size}

CONTENT:
{content}

Return a JSON object with these fields:
{{
    "document_type": "invoice|contract|report|correspondence|technical|proposal|presentation|spreadsheet|legal|financial|hr|marketing|other",
    "document_subtype": "more specific type or null",
    "summary": "1-2 sentence summary",
    "project_name": "detected project name or null",
    "client_name": "detected client/company name or null",
    "keywords": ["keyword1", "keyword2", ...],
    "people": ["Person Name 1", "Person Name 2"],
    "companies": ["Company 1", "Company 2"],
    "dates_mentioned": ["2024-01-15", "January 2024"],
    "amounts": ["$5,000", "€10,000"],
    "confidence": 0.0-1.0
}}

Only include detected values; use null for fields with no data found."""

    def __init__(self):
        self.client = None
        if settings.anthropic_api_key:
            self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

    @property
    def is_available(self) -> bool:
        return self.client is not None

    async def analyze_content(
        self,
        filename: str,
        extension: str,
        content: str,
        size_bytes: int = 0
    ) -> Dict[str, Any]:
        """Analyze file content and extract metadata."""
        if not self.is_available:
            return self._fallback_analysis(filename, extension, content)

        # Truncate content if too long
        max_content = 50000
        if len(content) > max_content:
            content = content[:max_content] + f"\n\n[... truncated {len(content) - max_content} chars ...]"

        prompt = self.ANALYSIS_PROMPT.format(
            filename=filename,
            extension=extension,
            size=self._format_size(size_bytes),
            content=content
        )

        try:
            response = self.client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=1024,
                messages=[{"role": "user", "content": prompt}]
            )

            # Parse JSON from response
            response_text = response.content[0].text

            # Handle markdown code blocks
            if "```json" in response_text:
                start = response_text.find("```json") + 7
                end = response_text.find("```", start)
                response_text = response_text[start:end].strip()
            elif "```" in response_text:
                start = response_text.find("```") + 3
                end = response_text.find("```", start)
                response_text = response_text[start:end].strip()

            return json.loads(response_text)

        except Exception as e:
            return {
                "document_type": "unknown",
                "summary": f"Analysis error: {str(e)}",
                "confidence": 0.0
            }

    async def get_embedding(self, text: str) -> Optional[List[float]]:
        """
        Get embedding vector for text.

        Note: Claude doesn't have a native embedding endpoint, so we use
        a workaround by having Claude generate a semantic representation
        that we then hash into a consistent vector space.

        For production, consider using OpenAI embeddings or a local model.
        """
        if not self.is_available:
            return None

        # For now, return None - in production you'd use OpenAI embeddings
        # or run a local embedding model
        # This is a placeholder for the semantic search functionality
        return None

    def _fallback_analysis(
        self,
        filename: str,
        extension: str,
        content: str
    ) -> Dict[str, Any]:
        """Simple fallback analysis without AI."""
        doc_type = self._guess_type_from_extension(extension)

        return {
            "document_type": doc_type,
            "summary": content[:200] if content else "",
            "keywords": self._extract_simple_keywords(content),
            "confidence": 0.3
        }

    def _guess_type_from_extension(self, ext: str) -> str:
        """Guess document type from extension."""
        ext = (ext or "").lower()
        mapping = {
            ".pdf": "document",
            ".doc": "document",
            ".docx": "document",
            ".xls": "spreadsheet",
            ".xlsx": "spreadsheet",
            ".ppt": "presentation",
            ".pptx": "presentation",
            ".txt": "document",
            ".csv": "spreadsheet",
            ".jpg": "image",
            ".png": "image",
            ".mp4": "media",
            ".mp3": "media",
        }
        return mapping.get(ext, "other")

    def _extract_simple_keywords(self, content: str, max_keywords: int = 10) -> List[str]:
        """Extract keywords using simple frequency analysis."""
        import re
        from collections import Counter

        if not content:
            return []

        words = re.findall(r'\b[a-zA-Z]{4,}\b', content.lower())

        stopwords = {
            'this', 'that', 'with', 'from', 'have', 'will', 'been', 'were',
            'they', 'their', 'what', 'when', 'where', 'which', 'would',
            'could', 'should', 'there', 'these', 'those', 'about', 'into',
            'than', 'then', 'them', 'your', 'more', 'some', 'such', 'only'
        }

        words = [w for w in words if w not in stopwords]
        counter = Counter(words)
        return [word for word, _ in counter.most_common(max_keywords)]

    def _format_size(self, size_bytes: int) -> str:
        """Format file size."""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024:
                return f"{size_bytes:.1f} {unit}"
            size_bytes /= 1024
        return f"{size_bytes:.1f} TB"
