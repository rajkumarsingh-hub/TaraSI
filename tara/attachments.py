"""Bounded, local-only preparation for files attached to chat messages."""

from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import mimetypes
import re
import shutil
import subprocess
import tempfile
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

MAX_ATTACHMENTS = 8
MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024
MAX_TOTAL_ATTACHMENT_BYTES = 14 * 1024 * 1024
MAX_EXTRACTED_CHARS = 48_000
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
IMAGE_SUFFIXES = {".bmp", ".tif", ".tiff", ".heic", ".heif", ".avif", ".svg"}
TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".xml", ".html", ".htm",
    ".yaml", ".yml", ".log", ".py", ".js", ".ts", ".css", ".sql", ".toml", ".ini",
}


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"br", "p", "div", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")


def _image_kind(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _normalize_image(data: bytes) -> tuple[bytes, str] | None:
    """Decode less common local image formats with macOS ImageIO via sips."""
    sips = shutil.which("sips")
    if not sips:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="tara-image-") as temporary:
            source = Path(temporary) / "source-image"
            output = Path(temporary) / "normalized.png"
            source.write_bytes(data)
            dimensions = subprocess.run(
                [sips, "-g", "pixelWidth", "-g", "pixelHeight", str(source)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if dimensions.returncode != 0:
                return None
            values = {
                key: int(value)
                for key, value in re.findall(r"(pixelWidth|pixelHeight):\s*(\d+)", dimensions.stdout)
            }
            width, height = values.get("pixelWidth", 0), values.get("pixelHeight", 0)
            if not width or not height or width * height > 50_000_000:
                return None
            converted = subprocess.run(
                [sips, "-s", "format", "png", "-Z", "2048", str(source), "--out", str(output)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if converted.returncode != 0 or not output.is_file() or output.stat().st_size > MAX_ATTACHMENT_BYTES * 2:
                return None
            image = output.read_bytes()
        if not image.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        return image, "image/png"
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
        return None


def _clip(text: str) -> str:
    text = text.replace("\x00", "")
    if len(text) > MAX_EXTRACTED_CHARS:
        return text[:MAX_EXTRACTED_CHARS] + "\n[Attachment text truncated.]"
    return text


def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    lines = []
    for paragraph in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
        value = "".join(node.text or "" for node in paragraph.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
        if value.strip():
            lines.append(value)
    return "\n".join(lines)


def _xlsx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        shared: list[str] = []
        try:
            strings = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(node.text or "" for node in item.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
                      for item in strings]
        except KeyError:
            pass
        sheets = sorted(name for name in archive.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name))
        output = []
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        for sheet_name in sheets[:20]:
            root = ElementTree.fromstring(archive.read(sheet_name))
            output.append(f"[{Path(sheet_name).stem}]")
            for row in root.iter(f"{ns}row"):
                cells = []
                for cell in row.findall(f"{ns}c"):
                    value = cell.find(f"{ns}v")
                    raw = value.text if value is not None else ""
                    if cell.get("t") == "s" and raw.isdigit() and int(raw) < len(shared):
                        raw = shared[int(raw)]
                    if cell.get("t") == "inlineStr":
                        inline = cell.find(f"{ns}is")
                        raw = "".join(node.text or "" for node in inline.iter(f"{ns}t")) if inline is not None else ""
                    cells.append(raw)
                output.append("\t".join(cells))
                if sum(map(len, output)) > MAX_EXTRACTED_CHARS:
                    return _clip("\n".join(output))
        return "\n".join(output)


def _extract_text(name: str, mime: str, data: bytes) -> tuple[str, str]:
    suffix = Path(name).suffix.lower()
    if suffix in TEXT_EXTENSIONS or mime.startswith("text/"):
        if suffix in {".csv", ".tsv"}:
            try:
                decoded = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                decoded = data.decode("cp1252", errors="replace")
            delimiter = "\t" if suffix == ".tsv" else ","
            rows = list(csv.reader(io.StringIO(decoded), delimiter=delimiter))
            return "\n".join("\t".join(row) for row in rows), "tabular text"
        try:
            decoded = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            decoded = data.decode("cp1252", errors="replace")
        if suffix in {".json"}:
            try:
                decoded = json.dumps(json.loads(decoded), ensure_ascii=False, indent=2)
            except json.JSONDecodeError:
                pass
        if suffix in {".html", ".htm"}:
            parser = _HTMLText()
            parser.feed(decoded)
            decoded = " ".join(" ".join(parser.parts).split())
        if suffix == ".xml":
            try:
                decoded = "\n".join(line.strip() for line in decoded.splitlines() if line.strip())
            except Exception:
                pass
        return decoded, "text"
    if suffix == ".docx":
        try:
            return _docx_text(data), "Word document text"
        except (KeyError, OSError, zipfile.BadZipFile, ElementTree.ParseError):
            return "", "This Word file could not be read as a DOCX document."
    if suffix == ".xlsx":
        try:
            return _xlsx_text(data), "spreadsheet cell data"
        except (KeyError, OSError, zipfile.BadZipFile, ElementTree.ParseError):
            return "", "This spreadsheet could not be read as an XLSX file."
    if suffix == ".pdf":
        executable = shutil.which("pdftotext")
        if executable:
            try:
                result = subprocess.run([executable, "-layout", "-", "-"], input=data, capture_output=True, timeout=30)
                if result.returncode == 0:
                    return result.stdout.decode("utf-8", errors="replace"), "PDF text"
            except (OSError, subprocess.SubprocessError):
                pass
        return "", "PDF text extraction is unavailable on this installation."
    return "", "This file type is attached, but Tara cannot extract its contents yet."


def prepare_attachments(raw_attachments) -> list[dict]:
    """Validate file payloads and extract supported content without persisting bytes."""
    if raw_attachments is None:
        return []
    if not isinstance(raw_attachments, list) or len(raw_attachments) > MAX_ATTACHMENTS:
        raise ValueError(f"Attach no more than {MAX_ATTACHMENTS} files at a time.")
    prepared = []
    total = 0
    for raw in raw_attachments:
        if not isinstance(raw, dict):
            raise ValueError("One of the attached files has invalid data.")
        name = Path(str(raw.get("name") or "attachment").replace("\\", "/")).name[:180]
        encoded = str(raw.get("data_base64") or "")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(f"{name} could not be read as an attachment.") from None
        if not data or len(data) > MAX_ATTACHMENT_BYTES:
            raise ValueError(f"Each attachment must be between 1 byte and {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.")
        total += len(data)
        if total > MAX_TOTAL_ATTACHMENT_BYTES:
            raise ValueError(f"Attachments together must be no larger than {MAX_TOTAL_ATTACHMENT_BYTES // (1024 * 1024)} MB.")
        mime = _image_kind(data) or mimetypes.guess_type(name)[0] or str(raw.get("mime_type") or "application/octet-stream")
        if mime in {"image/png", "image/jpeg"}:
            prepared.append({"name": name, "mime_type": mime, "kind": "image", "image_base64": base64.b64encode(data).decode("ascii"), "text": ""})
        elif mime in IMAGE_TYPES or mime.startswith("image/") or Path(name).suffix.lower() in IMAGE_SUFFIXES:
            normalized = _normalize_image(data)
            if normalized:
                image_data, image_mime = normalized
                prepared.append({"name": name, "mime_type": image_mime, "kind": "image", "image_base64": base64.b64encode(image_data).decode("ascii"), "text": ""})
            else:
                prepared.append({"name": name, "mime_type": mime, "kind": "unsupported", "image_base64": "", "text": "", "description": "This image format could not be decoded on this installation."})
        else:
            extracted, description = _extract_text(name, mime, data)
            prepared.append({"name": name, "mime_type": mime, "kind": "text" if extracted else "unsupported", "text": _clip(extracted), "description": description})
    return prepared
