"""BibTeX parsing, citation formatting and Word source-list export."""

from .bibtex import Entry, Person, parse_bibtex, parse_names
from .style import CitationEngine, Segment

__all__ = ["CitationEngine", "Entry", "Person", "Segment", "parse_bibtex", "parse_names"]
