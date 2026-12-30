"""Validate an uploaded PPTX template and derive its section structure.

validate_template_pptx(data, max_bytes) works on the bytes alone (it never writes
anything and never sees the client's filename) and raises TemplateUploadError with
a short fixed message: never file content, member names, paths or exception text.
Any other error inside the checks becomes MSG_NOT_PPTX, so nothing else escapes.

Checks, in this order:
1. size <= max_bytes; the scan hook (backend.ingest.scan.scan_upload) runs next,
   before anything is parsed; starts with PK\\x03\\x04; a zip with ppt/presentation.xml.
2. zip safety from the central directory alone (nothing inflated yet): no encrypted
   member, <= 2000 members, no duplicate names, total uncompressed <= 200 MiB,
   compression ratio <= 100:1 for each member of >= 1 MiB and for the archive once it
   is >= 1 MiB, no absolute name and none containing ".." or a backslash, and every
   XML part (by name) <= 4 MiB with all of them together <= 32 MiB.
3. macros, embedded objects, add-ins: member names (vbaProject.bin anywhere,
   ppt/embeddings/, ppt/activeX/; ppt/webextensions/ and customUI/ for add-ins), every
   ContentType in [Content_Types].xml (parsed, so character references and UTF-16/32
   cannot hide a value; parts typed as XML, media type before any ";" parameter, by
   Override or by Default extension, join the XML limits), then every member is
   inflated with a bounded reader that rejects a stream which does not end exactly at
   its declared size and CRC, and every relationship Type in every .rels part.
4. external content: TargetMode="External", or an internal Target that is an absolute
   URL (scheme:, //host or \\\\host).
   Every XML part (by name or by content type) is parsed with a hardened parser and is
   rejected if it declares a DOCTYPE (OPC forbids DTDs, and a DTD default attribute
   could add TargetMode="External" after the checks above), or if it has more than
   100,000 elements, or all XML parts together more than 400,000. python-pptx keeps
   every XML part as an lxml tree, measured at about 300 bytes of process memory per
   element (about 18x the bytes of dense XML), so the element count, not the byte
   size, is what bounds its memory.
5. python-pptx opens the REPACKED package (rebuilt from the bounded reads, so no lying
   header reaches it); some slide layout has a title (idx 0) and a BODY/OBJECT placeholder.
6. structure: one section per slide with a visible title, else one per title+body
   layout, at most 30; at most 300 slides and 200 shapes per slide are looked at, and
   text is read lazily from the a:t elements with a character and node budget.

The result's `data` is the repacked package: store and use THOSE bytes, not the upload.
Memory is bounded by the declared sizes: zipfile is never asked to read a member;
_inflate never produces more than file_size + 1 bytes of one member.
"""
from __future__ import annotations

import binascii
import io
import itertools
import re
import struct
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER

from backend.ingest import scan
from backend.store import is_blank_name

MiB = 1024 * 1024
MAX_MEMBERS = 2000
MAX_UNPACKED = 200 * MiB
MAX_RATIO = 100
RATIO_FLOOR = MiB          # the ratio rule applies once a member (or the archive) is this big
MAX_XML_PART = 4 * MiB     # a real slide is far below 1 MiB of XML
MAX_XML_TOTAL = 32 * MiB
MAX_XML_ELEMENTS_PART = 100_000    # python-pptx holds ~300 bytes per element (measured)
MAX_XML_ELEMENTS_TOTAL = 400_000
MAX_TEXT_NODES = 5_000             # a:p / a:t / a:br nodes read per shape
MAX_SECTIONS = 30
MAX_SLIDES_SCANNED = 300
MAX_SHAPES_PER_SLIDE = 200
TITLE_MAX = 200
PROMPT_MAX = 500
_CHUNK = 64 * 1024

MSG_TOO_LARGE = "This file is larger than the upload limit."
MSG_NOT_PPTX = "This file is not a valid PowerPoint (.pptx) file."
MSG_SCAN_REJECTED = "This file was rejected by the upload safety scan."
MSG_ENCRYPTED = "This file is encrypted or password protected, which is not allowed."
MSG_TOO_MANY_PARTS = "This file has too many internal parts to be a template."
MSG_UNPACKED_TOO_LARGE = "This file is too large once unpacked."
MSG_COMPRESSION = "This file is compressed in a way that is not allowed (it could be a zip bomb)."
MSG_UNSAFE_NAMES = "This file contains unsafe internal names, which are not allowed."
MSG_XML_TOO_LARGE = "This file has internal parts that are too large to process."
MSG_DAMAGED = "This file is damaged: its internal parts do not match their recorded sizes."
MSG_MACROS = "This file contains macros or embedded objects, which are not allowed."
MSG_ADDINS = "This file contains add-ins or custom toolbars, which are not allowed."
MSG_EXTERNAL = "This file links to external content, which is not allowed."
MSG_DTD = "This file contains document type declarations, which are not allowed."
MSG_NO_LAYOUT = "This file has no layout with a title and a body placeholder."
MSG_NO_SECTIONS = "This file has no slides or layouts to build a template from."

_MACRO_DIRS = ("ppt/embeddings/", "ppt/activex/")
_ADDIN_DIRS = ("ppt/webextensions/", "customui/")
# Office web add-ins (task panes with a store URL) and ribbon customisation.
_ADDIN_WORDS = ("webextension", "extensibility", "customui")
# Any ContentType or relationship Type containing one of these is a macro or an embedded object.
_MACRO_WORDS = ("macroenabled", "vba", "oleobject", "activex")
# Relationship types (last path segment) for embedded or executable content.
_MACRO_REL_TYPES = frozenset({"control", "package", "oleobject", "vbaproject", "vbadata",
                              "activexcontrol", "activexcontrolbinary", "keymapcustomizations"})
_BODY_TYPES = frozenset({PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT})
_DRIVE = re.compile(r"[A-Za-z]:")
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:|//|\\\\")
_DROP = frozenset({"Cf", "Cs", "Co", "Cn"})       # format (bidi, zero width, BOM), surrogate, private, unassigned
_SPACE = frozenset({"Cc", "Zl", "Zp", "Zs"})      # control and separator characters
_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")       # OOXML ST_Xstring escape; Office shows it decoded
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_A_P, _A_T, _A_BR = _A + "p", _A + "t", _A + "br"


class TemplateUploadError(ValueError):
    """An uploaded template was refused; str(e) is safe to show to the user."""


@dataclass
class TemplateInfo:
    sections: list[dict] = field(default_factory=list)   # [{"title", "prompt"}]
    layout_names: list[str] = field(default_factory=list)
    slide_count: int = 0
    data: bytes = b""     # the repacked package: what must be stored and later opened


def _fail(message: str):
    raise TemplateUploadError(message) from None


def validate_template_pptx(data: bytes, max_bytes: int) -> TemplateInfo:
    if len(data) > max_bytes:
        _fail(MSG_TOO_LARGE)
    try:
        scan.scan_upload(data)
    except Exception:  # a scanner's own error never reaches the user
        _fail(MSG_SCAN_REJECTED)
    try:
        return _validate(data)
    except TemplateUploadError as e:
        _fail(str(e))
    except Exception:  # RecursionError, MemoryError, a python-pptx parse error, ...
        _fail(MSG_NOT_PPTX)


def _validate(data: bytes) -> TemplateInfo:
    infos = _open_zip(data)
    _check_zip_safety(infos)                                     # 2
    _check_macro_names(infos)                                    # 3
    by_name = {i.filename: i for i in infos}
    if "[Content_Types].xml" not in by_name:
        _fail(MSG_NOT_PPTX)
    budget = _Budget()
    types = _parse(_inflate(data, by_name["[Content_Types].xml"]), budget)
    xml_typed = _xml_typed_parts(types, infos)
    _check_xml_sizes(infos, xml_typed)
    _check_content_types(types)
    parts = {i.filename: _inflate(data, i) for i in infos}       # bounded, exact reads
    rels = {n: _parse(b, budget) for n, b in parts.items() if n.lower().endswith(".rels")}
    _check_relationship_types(rels.values())
    _check_no_external_links(rels.values())                      # 4
    for name, body in parts.items():
        if name not in rels and name != "[Content_Types].xml" \
                and (name.lower().endswith(".xml") or name in xml_typed):
            _parse(body, budget)                                 # DOCTYPE and element caps
    package = _repack(infos, parts)
    prs = Presentation(io.BytesIO(package))                      # 5
    layouts = list(prs.slide_layouts)
    if not any(has_title_and_body(layout) for layout in layouts):
        _fail(MSG_NO_LAYOUT)
    sections = _slide_sections(prs) or _layout_sections(layouts)  # 6
    if not sections:
        _fail(MSG_NO_SECTIONS)
    return TemplateInfo(sections=sections, layout_names=[_clean(l.name, TITLE_MAX) for l in layouts],
                        slide_count=len(prs.slides), data=package)


# --- 1. a zip with a presentation part ---------------------------------------------

def _open_zip(data: bytes) -> list[zipfile.ZipInfo]:
    if not data.startswith(b"PK\x03\x04"):
        _fail(MSG_NOT_PPTX)
    try:
        infos = zipfile.ZipFile(io.BytesIO(data)).infolist()  # reads the central directory only
    except Exception:  # BadZipFile, a truncated or garbled directory, ...
        _fail(MSG_NOT_PPTX)
    if "ppt/presentation.xml" not in {i.filename for i in infos}:
        _fail(MSG_NOT_PPTX)
    return infos


# --- 2. zip safety (central directory only) -------------------------------------------

def _unsafe_name(name: str) -> bool:
    return name.startswith("/") or bool(_DRIVE.match(name)) or ".." in name or "\\" in name


def _too_compressed(size: int, packed: int) -> bool:
    return size >= RATIO_FLOOR and size > MAX_RATIO * packed


def _check_zip_safety(infos: list[zipfile.ZipInfo]) -> None:
    if any(i.flag_bits & 0x1 for i in infos):
        _fail(MSG_ENCRYPTED)
    if len(infos) > MAX_MEMBERS:
        _fail(MSG_TOO_MANY_PARTS)
    total = sum(i.file_size for i in infos)
    if total > MAX_UNPACKED:
        _fail(MSG_UNPACKED_TOO_LARGE)
    if any(_too_compressed(i.file_size, i.compress_size) for i in infos) \
            or _too_compressed(total, sum(i.compress_size for i in infos)):
        _fail(MSG_COMPRESSION)
    # orig_filename is the raw name: zipfile cuts it at a NUL and, on Windows, turns "\" into "/".
    if any(_unsafe_name(i.filename) or _unsafe_name(i.orig_filename) for i in infos):
        _fail(MSG_UNSAFE_NAMES)
    if len({i.filename.lower() for i in infos}) != len(infos):  # which copy wins differs by reader
        _fail(MSG_UNSAFE_NAMES)
    _check_xml_sizes(infos, set())


def _check_xml_sizes(infos: list[zipfile.ZipInfo], xml_typed: set[str]) -> None:
    """XML parts (by name, or typed as XML in [Content_Types].xml) are bounded: each
    <= MAX_XML_PART, all together <= MAX_XML_TOTAL. Declared sizes are exact (_inflate)."""
    sizes = [i.file_size for i in infos
             if i.filename.lower().endswith((".xml", ".rels")) or i.filename in xml_typed]
    if any(s > MAX_XML_PART for s in sizes) or sum(sizes) > MAX_XML_TOTAL:
        _fail(MSG_XML_TOO_LARGE)


# --- bounded member reads ---------------------------------------------------------------

def _inflate(data: bytes, info: zipfile.ZipInfo) -> bytes:
    """A member's bytes, read from its local header, never more than file_size + 1 bytes
    produced; MSG_DAMAGED unless the stream ends exactly at file_size with the right CRC."""
    off = info.header_offset
    head = data[off:off + 30]
    if len(head) != 30 or head[:4] != b"PK\x03\x04":
        _fail(MSG_DAMAGED)
    name_len, extra_len = struct.unpack("<HH", head[26:30])
    name = data[off + 30:off + 30 + name_len]
    encoding = "utf-8" if info.flag_bits & 0x800 else "cp437"
    if name != info.orig_filename.encode(encoding, "replace"):
        _fail(MSG_DAMAGED)  # the local header names another member
    start = off + 30 + name_len + extra_len
    raw = memoryview(data)[start:start + info.compress_size]
    if len(raw) != info.compress_size:
        _fail(MSG_DAMAGED)
    if info.compress_type == zipfile.ZIP_STORED:
        if info.compress_size != info.file_size:
            _fail(MSG_DAMAGED)
        out = bytes(raw)
    elif info.compress_type == zipfile.ZIP_DEFLATED:
        out = _bounded_deflate(raw, info.file_size)
    else:  # bzip2, lzma, ...: never written by PowerPoint
        _fail(MSG_NOT_PPTX)
    if binascii.crc32(out) != info.CRC:
        _fail(MSG_DAMAGED)
    return out


def _bounded_deflate(raw: memoryview, size: int) -> bytes:
    d = zlib.decompressobj(-15)
    out = bytearray()
    pos, pending = 0, b""
    while not d.eof:
        if not pending:
            if pos >= len(raw):
                break                                   # input ran out before the stream ended
            pending, pos = raw[pos:pos + _CHUNK], pos + _CHUNK
        out += d.decompress(pending, size + 1 - len(out))  # never more than one byte over
        pending = d.unconsumed_tail
        if len(out) > size:
            _fail(MSG_DAMAGED)                          # the stream is longer than declared
    if not d.eof or len(out) != size or d.unused_data or pending or pos < len(raw):
        _fail(MSG_DAMAGED)
    return bytes(out)


def _repack(infos: list[zipfile.ZipInfo], parts: dict[str, bytes]) -> bytes:
    """A new zip with honest headers, built only from the bounded reads."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in infos:
            zi = zipfile.ZipInfo(i.filename, date_time=i.date_time)
            zi.compress_type = i.compress_type
            zf.writestr(zi, parts[i.filename])
    return buf.getvalue()


# --- XML ----------------------------------------------------------------------------------

_UTF32_BOMS = {b"\xff\xfe\x00\x00": "UTF-32LE", b"\x00\x00\xfe\xff": "UTF-32BE"}


class _Budget:
    """Elements still allowed across all XML parts of one upload."""

    def __init__(self) -> None:
        self.left = MAX_XML_ELEMENTS_TOTAL


def _has_dtd(docinfo) -> bool:
    return bool(docinfo.doctype or docinfo.internalDTD is not None or docinfo.system_url or docinfo.public_id)


def _parse(body: bytes, budget: _Budget):
    """Parse one XML part with the hardened parser, counting elements as they are
    built: a DOCTYPE, more than MAX_XML_ELEMENTS_PART elements, or more than the
    upload's remaining budget stops the parse at once."""
    root, count = None, 0
    limit = min(MAX_XML_ELEMENTS_PART, budget.left)
    # libxml2's incremental parser does not detect UTF-32 from its BOM by itself.
    encoding = _UTF32_BOMS.get(body[:4])
    try:
        for _, el in etree.iterparse(io.BytesIO(body), events=("start",), encoding=encoding,
                                     resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False):
            if root is None:
                root = el
                if _has_dtd(el.getroottree().docinfo):
                    _fail(MSG_DTD)
            count += 1
            if count > limit:
                _fail(MSG_XML_TOO_LARGE)
    except TemplateUploadError:
        raise
    except Exception:  # malformed XML, an entity loop, a too-deep tree, ...
        _fail(MSG_NOT_PPTX)
    if root is None:
        _fail(MSG_NOT_PPTX)
    budget.left -= count
    return root


def _attrs(root, local: str):
    """Every attribute value whose local name is `local`, anywhere in the tree."""
    for el in root.iter(tag=etree.Element):  # elements only: comments and PIs carry no attributes
        for key, value in el.attrib.items():
            if etree.QName(key).localname == local:
                yield value


def _xml_typed_parts(types, infos: list[zipfile.ZipInfo]) -> set[str]:
    xml_ext, xml_names = set(), set()
    for el in types.iter(tag=etree.Element):
        tag = etree.QName(el).localname
        media = (el.get("ContentType") or "").split(";", 1)[0].strip().lower()  # drop "; charset=..."
        if not (media.endswith("/xml") or media.endswith("+xml")):
            continue
        if tag == "Default":
            xml_ext.add((el.get("Extension") or "").lower())
        elif tag == "Override":
            xml_names.add((el.get("PartName") or "").lstrip("/").lower())
    return {i.filename for i in infos
            if i.filename.lower() in xml_names or i.filename.rsplit(".", 1)[-1].lower() in xml_ext}


# --- 3. macros and embedded objects ------------------------------------------------

def _check_macro_names(infos: list[zipfile.ZipInfo]) -> None:
    for i in infos:
        name = i.filename.lower()
        if name.rsplit("/", 1)[-1] == "vbaproject.bin" or name.startswith(_MACRO_DIRS):
            _fail(MSG_MACROS)
        if name.startswith(_ADDIN_DIRS):
            _fail(MSG_ADDINS)


def _is_macro_word(value: str) -> bool:
    return any(w in value for w in _MACRO_WORDS)


def _is_addin_word(value: str) -> bool:
    return any(w in value for w in _ADDIN_WORDS)


def _check_content_types(types) -> None:
    values = [v.strip().lower() for v in _attrs(types, "ContentType")]
    if any(_is_macro_word(v) for v in values):
        _fail(MSG_MACROS)
    if any(_is_addin_word(v) for v in values):
        _fail(MSG_ADDINS)


def _check_relationship_types(rels) -> None:
    values = [v.strip().lower() for root in rels for v in _attrs(root, "Type")]
    if any(_is_macro_word(v) or v.rstrip("/").rsplit("/", 1)[-1] in _MACRO_REL_TYPES for v in values):
        _fail(MSG_MACROS)
    if any(_is_addin_word(v) for v in values):
        _fail(MSG_ADDINS)


# --- 4. external content ---------------------------------------------------------------

def _check_no_external_links(rels) -> None:
    for root in rels:
        if any(v.strip().lower() == "external" for v in _attrs(root, "TargetMode")):
            _fail(MSG_EXTERNAL)
        if any(_URL.match(v.strip()) for v in _attrs(root, "Target")):
            _fail(MSG_EXTERNAL)


# --- 5. a usable layout ----------------------------------------------------------------

def has_title_and_body(layout) -> bool:
    """A layout the exporter can fill: a title placeholder (idx 0) and a BODY or
    OBJECT placeholder. Date, footer, slide number, subtitle and picture
    placeholders are not a body. Only the first MAX_SHAPES_PER_SLIDE are looked at."""
    has_title = has_body = False
    for ph in itertools.islice(layout.placeholders, MAX_SHAPES_PER_SLIDE):
        fmt = ph.placeholder_format
        if fmt.idx == 0:
            has_title = True
        elif fmt.type in _BODY_TYPES:
            has_body = True
    return has_title and has_body


# --- 6. structure ----------------------------------------------------------------------

def _clean(text, limit: int) -> str:
    """One visible line of at most `limit` characters: control and separator
    characters become a space, format characters (bidi, zero width, BOM) and
    surrogate/private/unassigned code points are dropped, runs of spaces collapse.
    _xHHHH_ escapes are decoded first, as Office does when it shows the text.
    Only a bounded prefix of the input is looked at."""
    out = []
    text = _ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), str(text or "")[:limit * 8])
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in _SPACE:
            out.append(" ")
        elif cat not in _DROP:
            out.append(ch)
    return " ".join("".join(out).split())[:limit]


def _shape_text(shape, limit: int) -> str:
    """A shape's text, read lazily: paragraphs and line breaks become spaces, and
    reading stops after MAX_TEXT_NODES nodes or limit * 8 characters (python-pptx's
    text_frame.text would join every paragraph first)."""
    budget, used, out = limit * 8, 0, []
    for el in itertools.islice(shape._element.iter(_A_P, _A_T, _A_BR), MAX_TEXT_NODES):
        piece = (el.text or "")[:budget - used] if el.tag == _A_T else " "
        out.append(piece)
        used += len(piece)
        if used >= budget:
            break
    return _clean("".join(out), limit)


def _section(title: str, prompt: str) -> dict:
    return {"title": title, "prompt": prompt or "Describe " + title.lower()}


def _slide_sections(prs) -> list[dict]:
    sections = []
    for slide in itertools.islice(prs.slides, MAX_SLIDES_SCANNED):
        shapes = list(itertools.islice(slide.shapes, MAX_SHAPES_PER_SLIDE))
        title_shape = next((sh for sh in shapes if sh.is_placeholder and sh.placeholder_format.idx == 0), None)
        title = _shape_text(title_shape, TITLE_MAX) if title_shape is not None \
            and title_shape.has_text_frame else ""
        if is_blank_name(title):
            continue
        texts, length = [], 0
        for sh in shapes:
            if sh is title_shape or not sh.has_text_frame:
                continue
            text = _shape_text(sh, PROMPT_MAX)
            if text:
                texts.append(text)
                length += len(text) + 1
                if length > PROMPT_MAX:
                    break
        sections.append(_section(title, " ".join(texts)[:PROMPT_MAX]))
        if len(sections) == MAX_SECTIONS:
            break
    return sections


def _layout_sections(layouts) -> list[dict]:
    sections = []
    for layout in layouts:
        name = _clean(layout.name, TITLE_MAX)
        if has_title_and_body(layout) and not is_blank_name(name):
            sections.append(_section(name, ""))
            if len(sections) == MAX_SECTIONS:
                break
    return sections
