"""Detect supported academic document types and map them to parser families."""

from pathlib import Path

EXTENSION_TO_FILE_TYPE: dict[str, str] = {
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".pdf": "pdf",
    ".pptx": "pptx",
    ".ppt": "ppt",
    ".docx": "docx",
    ".png": "png",
    ".jpg": "jpg",
    ".jpeg": "jpg",
}

FILE_TYPE_TO_PARSER: dict[str, str] = {
    "txt": "text",
    "md": "text",
    "pdf": "pdf",
    "pptx": "pptx",
    "ppt": "ppt",
    "docx": "docx",
    "png": "image",
    "jpg": "image",
}


class UnsupportedFileTypeError(ValueError):
    """Raised when an input file extension is not supported by PrepNexus."""


def detect_file_type(file_path: str | Path) -> str:
    """Return the normalized file type (e.g. 'pdf', 'md', 'jpg') from path."""
    path = Path(file_path)
    ext = path.suffix.lower()
    if ext not in EXTENSION_TO_FILE_TYPE:
        supported = ", ".join(sorted(EXTENSION_TO_FILE_TYPE))
        raise UnsupportedFileTypeError(
            f"Unsupported file extension '{ext or '(none)'}' for '{path.name}'. "
            f"Supported extensions: {supported}."
        )
    return EXTENSION_TO_FILE_TYPE[ext]


def choose_parser(file_type: str) -> str:
    """Return the parser family responsible for handling a normalized file_type."""
    if file_type not in FILE_TYPE_TO_PARSER:
        raise UnsupportedFileTypeError(f"Unsupported file type '{file_type}'.")
    return FILE_TYPE_TO_PARSER[file_type]
