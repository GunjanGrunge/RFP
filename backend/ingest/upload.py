import io
import os
import uuid
import zipfile

_INNER = {"pptx": "ppt/presentation.xml", "docx": "word/document.xml"}
_SAFE_EXT = {"pptx", "docx", "pdf"}


def validate_upload(filename: str, data: bytes, max_bytes: int) -> str:
    """Check type by content and size; return the validated kind or raise ValueError."""
    if len(data) > max_bytes:
        raise ValueError(f"File exceeds max size of {max_bytes} bytes")
    kind = os.path.splitext(filename)[1].lower().lstrip(".")
    if kind == "pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("File content is not a PDF")
    elif kind in _INNER:
        if not data.startswith(b"PK\x03\x04"):
            raise ValueError(f"File content is not a valid {kind}")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if _INNER[kind] not in zf.namelist():
                    raise ValueError(f"File content is not a valid {kind}")
        except zipfile.BadZipFile:
            raise ValueError(f"File content is not a valid {kind}") from None
    else:
        raise ValueError(f"Unsupported file type: {kind or 'none'}")
    return kind


def save_upload(data: bytes, dest_dir: str, ext: str = "") -> str:
    """Write data under dest_dir with a generated name; ext is whitelisted."""
    os.makedirs(dest_dir, exist_ok=True)
    suffix = f".{ext}" if ext in _SAFE_EXT else ""
    path = os.path.join(dest_dir, uuid.uuid4().hex + suffix)
    with open(path, "xb") as f:
        f.write(data)
    return path
