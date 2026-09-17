"""kordoc 4.14 input policy; extension eligibility is not successful parsing."""
from pathlib import Path

PARSER_EXTENSIONS = frozenset({'.pdf', '.docx', '.xls', '.xlsx', '.hwp', '.hwpx', '.hwpml'})
IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.webp'})
EXTRACTION_EXTENSIONS = PARSER_EXTENSIONS | IMAGE_EXTENSIONS


def is_extractable(path):
    return Path(path).suffix.casefold() in EXTRACTION_EXTENSIONS
