"""validate_template_pptx: every rule is fed a real hostile file built here.

Each fixture breaks exactly one rule, so the expected message names the rule
that must catch it (a removed rule lets the file through, or reaches a later
rule with a different message).
"""
import dataclasses
import io
import re
import zipfile

import pytest
from pptx import Presentation
from pptx.util import Inches

from backend.ingest import scan, template_pptx
from backend.ingest.template_pptx import TemplateInfo, TemplateUploadError, validate_template_pptx

MiB = 1024 * 1024
LIMIT = 25 * MiB
M = template_pptx  # the message constants live on the module

NOT_PPTX = M.MSG_NOT_PPTX
TOO_LARGE = M.MSG_TOO_LARGE
ENCRYPTED = M.MSG_ENCRYPTED
TOO_MANY = M.MSG_TOO_MANY_PARTS
UNPACKED = M.MSG_UNPACKED_TOO_LARGE
BOMB = M.MSG_COMPRESSION
NAMES = M.MSG_UNSAFE_NAMES
MACROS = "This file contains macros or embedded objects, which are not allowed."
EXTERNAL = "This file links to external content, which is not allowed."
NO_LAYOUT = "This file has no layout with a title and a body placeholder."
NOTHING = "This file has no slides or layouts to build a template from."
SCANNED = M.MSG_SCAN_REJECTED

# Layouts of python-pptx's default template that have a title (idx 0) and a body
# (BODY or OBJECT) placeholder, in file order.
DEFAULT_CONTENT_LAYOUTS = [
    "Title and Content", "Section Header", "Two Content", "Comparison",
    "Content with Caption", "Picture with Caption", "Title and Vertical Text",
    "Vertical Title and Text",
]


# --- builders --------------------------------------------------------------------

def save(prs) -> bytes:
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def deck(*slides, layout=1) -> bytes:
    """A real pptx: one slide per (title, body) on the given layout."""
    prs = Presentation()
    for title, body in slides:
        s = prs.slides.add_slide(prs.slide_layouts[layout])
        if title is not None:
            s.shapes.title.text = title
        if body is not None:
            s.placeholders[1].text = body
    return save(prs)


def rezip(data: bytes, add=None, drop=(), replace=None, tweak=None, compression=zipfile.ZIP_DEFLATED) -> bytes:
    """Copy a zip, dropping/replacing/adding members; tweak(zf) runs before the
    central directory is written, so it can forge flags and sizes there."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression) as zf:
        for info in src.infolist():
            if info.filename in drop:
                continue
            body = (replace or {}).get(info.filename, src.read(info.filename))
            zf.writestr(info.filename, body)
        for name, body in (add or {}).items():
            zf.writestr(zipfile.ZipInfo(name), body, compress_type=compression)
        if tweak:
            tweak(zf)
    return out.getvalue()


def forge(name, file_size=None, compress_size=None, flag=None):
    def tweak(zf):
        zi = zf.getinfo(name)
        if file_size is not None:
            zi.file_size = file_size
        if compress_size is not None:
            zi.compress_size = compress_size
        if flag is not None:
            zi.flag_bits |= flag
    return tweak


def member(data, name):
    return zipfile.ZipFile(io.BytesIO(data)).read(name)


@pytest.fixture(scope="module")
def valid():
    return deck(("Scope", "What we need"), ("Pricing", "How we pay"))


def rejects(data, message, max_bytes=LIMIT):
    with pytest.raises(TemplateUploadError) as e:
        validate_template_pptx(data, max_bytes)
    assert str(e.value) == message
    return e.value


# --- the happy path and the result type -----------------------------------------

def test_valid_deck_gives_one_section_per_titled_slide(valid):
    info = validate_template_pptx(valid, LIMIT)
    assert isinstance(info, TemplateInfo) and dataclasses.is_dataclass(info)
    assert info.sections == [{"title": "Scope", "prompt": "What we need"},
                             {"title": "Pricing", "prompt": "How we pay"}]
    assert info.slide_count == 2
    assert info.layout_names == [l.name for l in Presentation().slide_layouts]


def test_template_upload_error_is_a_value_error():
    assert issubclass(TemplateUploadError, ValueError)


# --- rule 1: size, magic, zip, ppt/presentation.xml ------------------------------

def test_over_the_size_limit_is_rejected_and_at_the_limit_passes(valid):
    rejects(valid, TOO_LARGE, max_bytes=len(valid) - 1)
    assert validate_template_pptx(valid, len(valid)).slide_count == 2


@pytest.mark.parametrize("data", [
    b"",
    b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\ntrailer\n%%EOF\n",  # a PDF renamed .pptx
    b"\x00" * 64,
    b"PK\x05\x06" + b"\x00" * 18,  # an empty zip: no local file header first
], ids=["empty", "pdf", "zeros", "empty-zip"])
def test_files_that_are_not_zips_are_rejected(data):
    rejects(data, NOT_PPTX)


def test_truncated_zip_is_rejected(valid):
    assert valid[:4] == b"PK\x03\x04"
    rejects(valid[: len(valid) // 2], NOT_PPTX)


def test_zip_with_data_in_front_is_rejected(valid):
    # zipfile (and python-pptx) happily open a zip with anything prepended: a PDF/PPTX polyglot.
    polyglot = b"%PDF-1.7\n%junk\n" + valid
    assert Presentation(io.BytesIO(polyglot)).slides
    rejects(polyglot, NOT_PPTX)


def test_deck_whose_main_part_is_not_ppt_presentation_xml_is_rejected(valid):
    # python-pptx finds the main part through _rels/.rels, so this deck still opens.
    src = zipfile.ZipFile(io.BytesIO(valid))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for info in src.infolist():
            body = src.read(info.filename)
            name = info.filename.replace("presentation.xml", "main.xml")
            if info.filename in ("[Content_Types].xml", "_rels/.rels"):
                body = body.replace(b"/ppt/presentation.xml", b"/ppt/main.xml").replace(
                    b"ppt/presentation.xml", b"ppt/main.xml")
            zf.writestr(name, body)
    moved = out.getvalue()
    assert "ppt/presentation.xml" not in zipfile.ZipFile(io.BytesIO(moved)).namelist()
    assert len(Presentation(io.BytesIO(moved)).slides) == 2
    rejects(moved, NOT_PPTX)


def test_zip_without_presentation_part_is_rejected(valid):
    rejects(rezip(valid, drop={"ppt/presentation.xml"}), NOT_PPTX)


def test_docx_shaped_zip_is_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
    rejects(buf.getvalue(), NOT_PPTX)


# --- rule 2: zip safety -----------------------------------------------------------

def test_encrypted_member_flag_is_rejected(valid):
    rejects(rezip(valid, tweak=forge("ppt/presentation.xml", flag=0x1)), ENCRYPTED)


def test_more_than_2000_members_is_rejected_and_2000_passes(valid):
    have = len(zipfile.ZipFile(io.BytesIO(valid)).infolist())
    fill = {f"ppt/media/f{i}.txt": b"x" for i in range(2000 - have)}
    at_cap = rezip(valid, add=fill)
    assert len(zipfile.ZipFile(io.BytesIO(at_cap)).infolist()) == 2000
    assert validate_template_pptx(at_cap, LIMIT).slide_count == 2
    over = rezip(valid, add={**fill, "ppt/media/one-more.txt": b"x"})
    assert len(zipfile.ZipFile(io.BytesIO(over)).infolist()) == 2001
    rejects(over, TOO_MANY)


def _total(data):
    return sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist())


def infos(*sizes):
    """Central-directory entries (file_size, compress_size), for the exact boundaries.

    python-pptx reads every member, so a file whose header lies about a size cannot
    pass end to end; the at-the-limit cases are checked on the zip-safety step alone.
    """
    out = []
    for n, (size, packed) in enumerate(sizes):
        zi = zipfile.ZipInfo(f"ppt/m{n}.bin")
        zi.file_size, zi.compress_size = size, packed
        out.append(zi)
    return out


def test_declared_unpacked_total_over_200_mib_is_rejected(valid):
    base = rezip(valid, add={"ppt/media/big.bin": b"x"})
    exact = 200 * MiB - (_total(base) - 1)  # the forged member brings the total to exactly 200 MiB
    over = rezip(valid, add={"ppt/media/big.bin": b"x"}, tweak=forge("ppt/media/big.bin", exact + 1, exact // 50))
    assert _total(over) == 200 * MiB + 1
    rejects(over, UNPACKED)


def test_unpacked_total_of_exactly_200_mib_passes_the_zip_safety_step():
    M._check_zip_safety(infos((100 * MiB, 2 * MiB), (100 * MiB, 2 * MiB)))
    with pytest.raises(TemplateUploadError, match="unpacked"):
        M._check_zip_safety(infos((100 * MiB, 2 * MiB), (100 * MiB + 1, 2 * MiB)))


@pytest.fixture(scope="module")
def zip_bomb(valid):
    """A real zip bomb: a 160 MiB run of zeros that deflates to well under 1 MiB."""
    bomb = rezip(valid, add={"ppt/media/filler.bin": bytes(160 * MiB)})
    info = zipfile.ZipFile(io.BytesIO(bomb)).getinfo("ppt/media/filler.bin")
    assert info.file_size == 160 * MiB and info.compress_size < MiB
    return bomb


def test_real_zip_bomb_is_rejected_without_decompressing_it(zip_bomb, monkeypatch):
    opened = []
    real_open = zipfile.ZipFile.open

    def spy(self, name, *a, **kw):
        opened.append(name.filename if isinstance(name, zipfile.ZipInfo) else name)
        return real_open(self, name, *a, **kw)

    monkeypatch.setattr(zipfile.ZipFile, "open", spy)
    rejects(zip_bomb, BOMB)
    assert "ppt/media/filler.bin" not in opened


def test_highly_compressed_member_under_1_mib_is_allowed_and_at_1_mib_is_rejected(valid):
    small = rezip(valid, add={"ppt/media/z.bin": bytes(MiB - 1)})
    assert validate_template_pptx(small, LIMIT).slide_count == 2
    rejects(rezip(valid, add={"ppt/media/z.bin": bytes(MiB)}), BOMB)


def test_member_ratio_just_over_100_is_rejected(valid):
    add = {"ppt/media/r.bin": b"x"}
    rejects(rezip(valid, add=add, tweak=forge("ppt/media/r.bin", 2_000_000, 19_999)), BOMB)
    rejects(rezip(valid, add=add, tweak=forge("ppt/media/r.bin", 2_000_000, 0)), BOMB)


def test_ratio_of_exactly_100_passes_the_zip_safety_step():
    M._check_zip_safety(infos((2_000_000, 20_000)))                       # one member at 100:1
    M._check_zip_safety(infos((MiB - 1, 1), (MiB - 1, 1), (2 * MiB, 3 * MiB)))  # overall 100:1 or less
    M._check_zip_safety(infos((MiB - 1, 0)))                              # under 1 MiB: any ratio
    M._check_zip_safety(infos((MiB - 1, 10486), (MiB - 1, 10486)))        # overall 2097150:20972, under 100:1
    M._check_zip_safety(infos((MiB // 2, 0), (MiB // 2 - 1, 0)))          # archive under 1 MiB: any ratio
    for bad in (infos((2_000_000, 19_999)), infos((MiB, 0)),
                infos((MiB - 1, 10485), (MiB - 1, 10486)),                # overall 2097150:20971, just over
                infos((MiB // 2, 0), (MiB // 2, 0))):                     # archive reaches 1 MiB
        with pytest.raises(TemplateUploadError, match="zip bomb"):
            M._check_zip_safety(bad)


def test_overall_ratio_over_100_is_rejected_even_when_each_member_is_small(valid):
    many = {f"ppt/media/z{i}.bin": bytes(MiB - 1) for i in range(30)}
    data = rezip(valid, add=many)
    infos = zipfile.ZipFile(io.BytesIO(data)).infolist()
    assert all(i.file_size < MiB for i in infos)
    assert sum(i.file_size for i in infos) > 100 * sum(i.compress_size for i in infos)
    rejects(data, BOMB)


@pytest.mark.parametrize("name", [
    "../evil.xml", "ppt/../../evil.xml", "ppt/slides/..", "ppt\\slides\\evil.xml",
    "/etc/evil.xml", "C:/evil.xml", "c:evil.xml",
])
def test_unsafe_member_names_are_rejected(valid, name):
    data = rezip(valid, add={name: b"<x/>"})
    assert name in zipfile.ZipFile(io.BytesIO(data)).namelist()
    rejects(data, NAMES)


def test_member_name_hiding_dot_dot_after_a_nul_is_rejected(valid):
    # zipfile cuts a name at NUL, so .filename looks harmless; the raw name does not.
    planted = "ppt/media/xQ../../evil.xml"
    data = rezip(valid, add={planted: b"<x/>"})
    raw = planted.encode()
    assert data.count(raw) == 2  # local header and central directory
    data = data.replace(raw, raw.replace(b"Q", b"\x00"))
    info = next(i for i in zipfile.ZipFile(io.BytesIO(data)).infolist() if i.orig_filename != i.filename)
    assert info.filename == "ppt/media/x" and ".." in info.orig_filename
    rejects(data, NAMES)


# --- rule 3: macros and embedded objects -----------------------------------------

@pytest.mark.parametrize("name", [
    "ppt/vbaProject.bin", "PPT/VBAProject.bin", "ppt/embeddings/oleObject1.bin",
    "ppt/embeddings/Microsoft_Excel_Worksheet.xlsx", "ppt/activeX/activeX1.xml", "ppt/media/vbaProject.bin",
])
def test_macro_and_embedded_object_members_are_rejected(valid, name):
    rejects(rezip(valid, add={name: b"\xd0\xcf\x11\xe0"}), MACROS)


@pytest.mark.parametrize("ctype", [
    "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml",
    "application/vnd.ms-powerpoint.slideshow.macroEnabled.main+xml",
])
def test_macro_enabled_content_type_is_rejected(valid, ctype):
    types = member(valid, "[Content_Types].xml").decode()
    main = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
    assert main in types
    rejects(rezip(valid, replace={"[Content_Types].xml": types.replace(main, ctype).encode()}), MACROS)


def test_macro_content_type_in_a_utf16_content_types_part_is_rejected(valid):
    types = member(valid, "[Content_Types].xml").decode()
    main = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
    macro = "application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml"
    utf16 = types.replace(main, macro).replace('encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16")
    data = rezip(valid, replace={"[Content_Types].xml": utf16})
    assert b"macroEnabled" not in member(data, "[Content_Types].xml")
    assert Presentation(io.BytesIO(data)).slides  # python-pptx opens it: only rule 3 stops it
    rejects(data, MACROS)


# --- rule 4: external relationships ----------------------------------------------

def test_external_hyperlink_is_rejected():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Links"
    run = s.placeholders[1].text_frame.paragraphs[0].add_run()
    run.text = "click"
    run.hyperlink.address = "http://attacker.example/track"
    data = save(prs)
    assert b'TargetMode="External"' in member(data, "ppt/slides/_rels/slide1.xml.rels")
    rejects(data, EXTERNAL)


def _with_slide_rel(valid, rel: bytes):
    name = "ppt/slides/_rels/slide1.xml.rels"
    rels = member(valid, name)
    return rezip(valid, replace={name: rels.replace(b"</Relationships>", rel + b"</Relationships>")})


IMAGE = b"http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"


@pytest.mark.parametrize("rel", [
    b'<Relationship Id="rId99" Type="' + IMAGE + b'" Target="http://attacker.example/x.png" TargetMode="External"/>',
    b"<Relationship Id='rId99' Type='" + IMAGE + b"' Target='file:///etc/passwd' TargetMode='External'/>",
    b'<Relationship Id="rId99" Type="' + IMAGE + b'" Target="\\\\host\\share\\x.png" TargetMode = "External" />',
    b'<Relationship Id="rId99" Type="' + IMAGE + b'" Target="http://attacker.example/x.png" TargetMode=" external"/>',
    b'<Relationship Id="rId99" Type="' + IMAGE + b'" Target="logo.png" TargetMode="External"/>',
    b'<Relationship Id="rId99" Type="' + IMAGE + b'" Target="pics/logo.png" TargetMode=" external "/>',
    b'<Relationship xmlns:q="urn:q" Id="rId99" Type="' + IMAGE + b'" Target="logo.png" q:TargetMode="External"/>',
], ids=["image-http", "single-quotes", "unc-spaced", "lower-case-padded", "relative-target",
        "relative-target-lower", "foreign-prefixed"])
def test_external_image_relationship_is_rejected(valid, rel):
    rejects(_with_slide_rel(valid, rel), EXTERNAL)


def test_external_relationship_in_utf16_rels_is_rejected(valid):
    name = "ppt/slides/_rels/slide1.xml.rels"
    rels = member(valid, name).decode("utf-8").replace('encoding="UTF-8"', 'encoding="UTF-16"')
    rels = rels.replace("</Relationships>", '<Relationship Id="rId99" Type="' + IMAGE.decode()
                        + '" Target="http://attacker.example/x.png" TargetMode="External"/></Relationships>')
    data = rezip(valid, replace={name: rels.encode("utf-16")})
    assert b"External" not in member(data, name)  # invisible to a plain byte search
    rejects(data, EXTERNAL)


def test_malformed_rels_part_is_rejected_even_if_python_pptx_never_reads_it(valid):
    orphan = "ppt/media/_rels/unused.png.rels"
    data = rezip(valid, add={orphan: b'<Relationships><Relationship TargetMode="External" Target="http://x'})
    rejects(data, NOT_PPTX)


def test_internal_relationships_are_fine(valid):
    assert b"TargetMode" not in member(valid, "ppt/slides/_rels/slide1.xml.rels")
    assert validate_template_pptx(valid, LIMIT).slide_count == 2


# --- rule 5: opens with python-pptx and has a title + body layout ------------------

def test_presentation_part_that_python_pptx_cannot_open_is_rejected(valid):
    rejects(rezip(valid, replace={"ppt/presentation.xml": b"<not-a-presentation"}), NOT_PPTX)


def test_potx_template_content_type_is_rejected(valid):
    types = member(valid, "[Content_Types].xml").decode()
    main = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
    potx = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
    rejects(rezip(valid, replace={"[Content_Types].xml": types.replace(main, potx).encode()}), NOT_PPTX)


def _only_layouts(keep):
    prs = Presentation()
    for layout in list(prs.slide_layouts):
        if layout.name not in keep:
            prs.slide_layouts.remove(layout)
    assert [l.name for l in prs.slide_layouts] == [n for n in DEFAULT_ORDER if n in keep]
    return prs


DEFAULT_ORDER = [l.name for l in Presentation().slide_layouts]


def test_deck_without_a_title_and_body_layout_is_rejected():
    # "Title Only" has a title plus date/footer/slide-number placeholders: no body.
    # "Title Slide" has a title plus a SUBTITLE: not a body either.
    prs = _only_layouts(["Title Slide", "Title Only", "Blank"])
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Hello"
    rejects(save(prs), NO_LAYOUT)


def test_one_title_and_body_layout_is_enough():
    prs = _only_layouts(["Title Only", "Section Header"])
    info = validate_template_pptx(save(prs), LIMIT)
    assert info.sections == [{"title": "Section Header", "prompt": "Describe section header"}]
    assert info.layout_names == ["Section Header", "Title Only"]


def test_has_title_and_body_predicate():
    by_name = {l.name: l for l in Presentation().slide_layouts}
    assert [n for n, l in by_name.items() if template_pptx.has_title_and_body(l)] == DEFAULT_CONTENT_LAYOUTS


# --- rule 6: structure ------------------------------------------------------------

def test_slide_less_deck_falls_back_to_layout_names():
    info = validate_template_pptx(save(Presentation()), LIMIT)
    assert info.slide_count == 0
    assert info.sections == [{"title": n, "prompt": "Describe " + n.lower()} for n in DEFAULT_CONTENT_LAYOUTS]


def test_title_less_deck_falls_back_to_layout_names():
    prs = Presentation()
    for _ in range(3):
        s = prs.slides.add_slide(prs.slide_layouts[6])  # Blank: no title placeholder
        s.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = "loose text"
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = " \u200b\t "  # a title that shows nothing
    s.placeholders[1].text = "body under a blank title"
    info = validate_template_pptx(save(prs), LIMIT)
    assert info.slide_count == 4
    assert [s["title"] for s in info.sections] == DEFAULT_CONTENT_LAYOUTS


def test_slides_without_titles_are_skipped_but_titled_ones_kept():
    data = deck(("One", "b1"), (None, "orphan body"), ("Three", None))
    info = validate_template_pptx(data, LIMIT)
    assert info.sections == [{"title": "One", "prompt": "b1"}, {"title": "Three", "prompt": "Describe three"}]
    assert info.slide_count == 3


def test_prompt_joins_all_other_text_on_the_slide():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Scope"
    s.placeholders[1].text = "First para\nSecond\vline"
    s.shapes.add_textbox(Inches(1), Inches(5), Inches(4), Inches(1)).text_frame.text = "  box   text "
    info = validate_template_pptx(save(prs), LIMIT)
    assert info.sections == [{"title": "Scope", "prompt": "First para Second line box text"}]


def test_more_than_30_titled_slides_are_capped_at_30():
    data = deck(*[(f"Section {i}", f"Body {i}") for i in range(1, 36)])
    info = validate_template_pptx(data, LIMIT)
    assert info.slide_count == 35
    assert [s["title"] for s in info.sections] == [f"Section {i}" for i in range(1, 31)]


def test_layout_fallback_is_capped_at_30_sections():
    prs = Presentation()
    for i in range(40):  # 40 more title+body layouts, added the way PowerPoint stores them
        _add_layout_copy(prs, prs.slide_layouts[1], f"Brand {i}")
    info = validate_template_pptx(save(prs), LIMIT)
    assert len(info.layout_names) == 51
    assert [s["title"] for s in info.sections] == DEFAULT_CONTENT_LAYOUTS + [f"Brand {i}" for i in range(22)]


def test_long_titles_and_prompts_are_truncated():
    title, body = "T" * 450, "b " * 1000
    info = validate_template_pptx(deck((title, body)), LIMIT)
    assert info.sections[0]["title"] == "T" * 200
    assert len(info.sections[0]["prompt"]) == 500 and info.sections[0]["prompt"].startswith("b b")


def test_empty_body_prompt_uses_the_truncated_title():
    info = validate_template_pptx(deck(("Q" * 300, None)), LIMIT)
    assert info.sections == [{"title": "Q" * 200, "prompt": "Describe " + "q" * 200}]


def test_title_whitespace_is_collapsed():
    info = validate_template_pptx(deck(("  Our\nPricing \v Model ", "x")), LIMIT)
    assert info.sections[0]["title"] == "Our Pricing Model"


def test_only_blank_named_layouts_and_no_slides_is_rejected():
    prs = _only_layouts(["Title and Content"])
    prs.slide_layouts[0]._element.cSld.set("name", " \u200b ")
    rejects(save(prs), NOTHING)


# --- branded deck: the realistic case must pass -------------------------------------

def _add_layout_copy(prs, src_layout, name):
    """Add a copy of src_layout to the first master as a new layout part, with its
    own content type, master relationship and sldLayoutId (what PowerPoint does)."""
    import copy
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.opc.packuri import PackURI
    from pptx.parts.slide import SlideLayoutPart

    master_part = prs.slide_master.part
    n = len(prs.slide_layouts) + 1
    element = copy.deepcopy(src_layout._element)
    element.cSld.set("name", name)
    part = SlideLayoutPart(PackURI(f"/ppt/slideLayouts/slideLayout{n + 100}.xml"),
                           src_layout.part.content_type, prs.part.package, element)
    part.relate_to(master_part, RT.SLIDE_MASTER)
    rid = master_part.relate_to(part, RT.SLIDE_LAYOUT)
    lst = prs.slide_master._element.get_or_add_sldLayoutIdLst()
    new_id = max(int(e.get("id")) for e in lst) + 1
    entry = lst.makeelement(lst[0].tag, {"id": str(new_id)})
    entry.set("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", rid)
    lst.append(entry)


@pytest.fixture(scope="module")
def branded():
    prs = Presentation()
    _add_layout_copy(prs, prs.slide_layouts[1], "Brand Content")
    # A logo-like shape on the master.
    from pptx.enum.shapes import MSO_SHAPE
    spTree = prs.slide_master.shapes._spTree
    tmp = Presentation().slides.add_slide(Presentation().slide_layouts[6])
    logo = tmp.shapes.add_shape(MSO_SHAPE.OVAL, Inches(0.2), Inches(0.2), Inches(0.5), Inches(0.5))
    logo.name = "Brand Logo"
    spTree.append(logo._element)
    s = prs.slides.add_slide(prs.slide_layouts.get_by_name("Brand Content"))
    s.shapes.title.text = "Executive summary"
    s.placeholders[1].text = "Who we are"
    data = save(prs)
    theme = member(data, "ppt/theme/theme1.xml")
    accent = re.search(rb"<a:accent1>.*?</a:accent1>", theme, re.S).group(0)
    data = rezip(data, replace={"ppt/theme/theme1.xml": theme.replace(
        accent, b'<a:accent1><a:srgbClr val="C8102E"/></a:accent1>')})
    return data


def test_branded_deck_passes(branded):
    assert b'val="C8102E"' in member(branded, "ppt/theme/theme1.xml")
    prs = Presentation(io.BytesIO(branded))
    assert "Brand Logo" in [sh.name for sh in prs.slide_master.shapes]
    info = validate_template_pptx(branded, LIMIT)
    assert info.layout_names[-1] == "Brand Content" and len(info.layout_names) == 12
    assert info.sections == [{"title": "Executive summary", "prompt": "Who we are"}]
    assert info.slide_count == 1


# --- the scan hook ------------------------------------------------------------------

def test_default_scan_hook_accepts_everything(valid):
    assert scan.scan_upload(valid) is None
    assert scan.scan_upload(b"") is None


def test_scan_hook_sees_the_exact_bytes_and_can_reject(valid, monkeypatch):
    seen = []

    def scanner(data):
        seen.append(data)
        raise ValueError("EICAR-Test-Signature found at /srv/uploads/tmp1234")

    monkeypatch.setattr(scan, "scan_upload", scanner)
    err = rejects(valid, SCANNED)
    assert seen == [valid]
    assert "EICAR" not in str(err) and "/srv" not in str(err)


def test_scan_hook_runs_before_the_zip_is_parsed(valid, monkeypatch):
    calls = []
    monkeypatch.setattr(scan, "scan_upload", lambda d: calls.append(len(d)))
    rejects(rezip(valid, add={"../evil.xml": b"x"}), NAMES)
    assert len(calls) == 1
    monkeypatch.setattr(scan, "scan_upload", lambda d: (_ for _ in ()).throw(ValueError("no")))
    rejects(rezip(valid, add={"../evil.xml": b"x"}), SCANNED)


def test_scan_hook_is_not_given_an_oversized_file(valid, monkeypatch):
    calls = []
    monkeypatch.setattr(scan, "scan_upload", lambda d: calls.append(d))
    rejects(valid, TOO_LARGE, max_bytes=10)
    assert calls == []


# --- messages are user safe -----------------------------------------------------------

def _hostile_files(valid):
    yield b"", LIMIT
    yield b"%PDF-1.4 /etc/passwd", LIMIT
    yield valid[:300], LIMIT
    yield valid, 5
    yield rezip(valid, tweak=forge("ppt/presentation.xml", flag=1)), LIMIT
    yield rezip(valid, add={f"m/{i}": b"" for i in range(2001)}), LIMIT
    yield rezip(valid, add={"ppt/media/b": b"x"}, tweak=forge("ppt/media/b", 300 * MiB, 100 * MiB)), LIMIT
    yield rezip(valid, add={"ppt/media/z": bytes(2 * MiB)}), LIMIT
    yield rezip(valid, add={"../../etc/passwd": b"x"}), LIMIT
    yield rezip(valid, add={"C:\\Windows\\evil": b"x"}), LIMIT
    yield rezip(valid, add={"ppt/vbaProject.bin": b"x"}), LIMIT
    yield _with_slide_rel(valid, b'<Relationship Id="rId9" Type="' + IMAGE
                          + b'" Target="file:///etc/shadow" TargetMode="External"/>'), LIMIT
    yield rezip(valid, replace={"ppt/presentation.xml": b"<broken"}), LIMIT
    yield rezip(valid, replace={"ppt/slides/_rels/slide1.xml.rels": b"<broken /etc/passwd"}), LIMIT
    yield save(_only_layouts(["Blank"])), LIMIT


def test_no_message_carries_a_path_member_name_or_exception_text(valid, monkeypatch):
    known = {NOT_PPTX, TOO_LARGE, ENCRYPTED, TOO_MANY, UNPACKED, BOMB, NAMES, MACROS, EXTERNAL,
             NO_LAYOUT, NOTHING, SCANNED}
    seen = set()
    for data, limit in _hostile_files(valid):
        with pytest.raises(TemplateUploadError) as e:
            validate_template_pptx(data, limit)
        msg = str(e.value)
        seen.add(msg)
        assert msg in known
        assert e.value.__cause__ is None and e.value.__suppress_context__
        for leak in ("/", "\\", "etc", "passwd", "vba", "Error", "zip file", "rId", ".xml", "line"):
            assert leak not in msg, (leak, msg)
    assert len(seen) >= 10


# =====================================================================================
# After review 1: lying headers, hidden macros, DTDs, raw exceptions, bounded work.
# =====================================================================================

import binascii
import struct
import time
import tracemalloc
import unicodedata
import zlib

DAMAGED = M.MSG_DAMAGED
DTD = M.MSG_DTD
XML_TOO_LARGE = M.MSG_XML_TOO_LARGE
GiB = 1024 * MiB
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
MAIN_CT = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
LAYOUT_RELS = "ppt/slideLayouts/_rels/slideLayout1.xml.rels"
SLIDE = "ppt/slides/slide1.xml"
SLIDE_RELS = "ppt/slides/_rels/slide1.xml.rels"


def zeros_stream(mib: int) -> bytes:
    """A raw deflate stream of `mib` MiB of zeros, ~1 KiB per MiB: one full-flush block
    repeated (each block is self-contained), then an empty final block."""
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return (c.compress(bytes(MiB)) + c.flush(zlib.Z_FULL_FLUSH)) * mib + b"\x03\x00"


def test_zeros_stream_helper_is_a_real_deflate_stream():
    d = zlib.decompressobj(-15)
    assert d.decompress(zeros_stream(3)) == bytes(3 * MiB) and d.eof and not d.unused_data


def with_raw_member(data, name, stream, file_size, crc, compress_type=zipfile.ZIP_DEFLATED, local_name=None,
                    signature=None):
    """Append a member written by hand: its central-directory sizes and CRC are whatever
    the caller says, whatever `stream` really holds (what zipfile's writer never does)."""
    def tweak(zf):
        zi = zipfile.ZipInfo(name)
        zi.compress_type, zi.file_size, zi.compress_size, zi.CRC = compress_type, file_size, len(stream), crc
        zi.header_offset = zf.fp.tell()
        header = zi.FileHeader(False)
        if local_name is not None:
            header = header.replace(name.encode(), local_name.encode())
        if signature is not None:
            header = signature + header[4:]
        zf.fp.write(header)
        zf.fp.write(stream)
        zf.filelist.append(zi)
        zf.NameToInfo[name] = zi
        zf.start_dir = zf.fp.tell()
    return rezip(data, tweak=tweak)


@pytest.fixture(scope="module")
def two_gib_zeros():
    return zeros_stream(2048)


def measure(data, max_bytes=LIMIT):
    """(error message or None, seconds, peak traced MiB) for one validation."""
    tracemalloc.start()
    t = time.perf_counter()
    try:
        validate_template_pptx(data, max_bytes)
        msg = None
    except TemplateUploadError as e:
        msg = str(e)
    finally:
        elapsed = time.perf_counter() - t
        peak = tracemalloc.get_traced_memory()[1] / MiB
        tracemalloc.stop()
    return msg, elapsed, peak


# --- finding 1: a member whose header lies about its size --------------------------------

@pytest.mark.parametrize("name", ["ppt/media/pad.bin", "ppt/slides/_rels/extra.xml.rels", "docProps/custom.xml"])
def test_2_mb_upload_whose_header_lies_is_rejected_fast_without_inflating(valid, two_gib_zeros, name):
    # Declares 1000 bytes (with the CRC of those 1000 zero bytes), carries 2 GiB of zeros.
    data = with_raw_member(valid, name, two_gib_zeros, 1000, binascii.crc32(bytes(1000)))
    assert 2 * MiB < len(data) < 3 * MiB
    msg, elapsed, peak = measure(data)
    assert msg == DAMAGED
    assert elapsed < 2.0, elapsed
    assert peak < 8, f"peak traced memory {peak:.1f} MiB"


def test_valid_deck_validation_stays_small_in_memory(valid):
    msg, elapsed, peak = measure(valid)
    assert msg is None and peak < 30, peak


@pytest.mark.parametrize("case", ["stream-shorter", "bad-crc", "stored-size-mismatch", "trailing-data",
                                  "local-name-differs", "bzip2", "truncated-stream", "no-final-block",
                                  "bad-local-signature"])
def test_members_that_do_not_match_their_index_are_rejected(valid, case):
    body = b"<x>" + b"y" * 5000 + b"</x>"
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    stream = c.compress(body) + c.flush()
    crc = binascii.crc32(body)
    args = {
        "stream-shorter": (stream, len(body) + 10, crc),
        "bad-crc": (stream, len(body), crc ^ 1),
        "stored-size-mismatch": (body, len(body) + 1, crc, zipfile.ZIP_STORED),
        "trailing-data": (stream + b"\x00garbage", len(body), crc),
        "local-name-differs": (stream, len(body), crc, zipfile.ZIP_DEFLATED, "ppt/media/evil.xml"),
        "bzip2": (stream, len(body), crc, zipfile.ZIP_BZIP2),
        "truncated-stream": (stream[: len(stream) // 2], len(body), crc),
        "no-final-block": None,  # built below: every byte of the body is there, but the stream never ends
        "bad-local-signature": (stream, len(body), crc),
    }[case]
    if case == "no-final-block":
        c2 = zlib.compressobj(6, zlib.DEFLATED, -15)
        unended = c2.compress(body) + c2.flush(zlib.Z_SYNC_FLUSH)
        d = zlib.decompressobj(-15)
        assert d.decompress(unended) == body and not d.eof
        args = (unended, len(body), crc)
    kw = {"signature": b"PK\x03\x05"} if case == "bad-local-signature" else {}
    data = with_raw_member(valid, "ppt/media/ok-x.xml", *args, **kw)
    rejects(data, NOT_PPTX if case == "bzip2" else DAMAGED)


def test_hand_written_honest_member_passes(valid):
    body = b"<x>" + b"y" * 5000 + b"</x>"
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    data = with_raw_member(valid, "ppt/media/ok-x.xml", c.compress(body) + c.flush(), len(body), binascii.crc32(body))
    assert validate_template_pptx(data, LIMIT).slide_count == 2


def test_result_carries_the_repacked_package_built_from_the_bounded_reads(valid):
    padded = with_raw_member(valid, "ppt/media/pad.bin", zeros_stream(1), MiB - 1,
                             binascii.crc32(bytes(MiB - 1)))  # 1 MiB stream, declared 1 byte short
    rejects(padded, DAMAGED)
    info = validate_template_pptx(valid, LIMIT)
    assert isinstance(info.data, bytes) and info.data.startswith(b"PK\x03\x04")
    src, out = zipfile.ZipFile(io.BytesIO(valid)), zipfile.ZipFile(io.BytesIO(info.data))
    assert out.namelist() == src.namelist()
    assert all(out.read(n) == src.read(n) for n in src.namelist())
    assert out.testzip() is None
    assert len(Presentation(io.BytesIO(info.data)).slides) == 2
    again = validate_template_pptx(info.data, LIMIT)  # the repacked file is itself valid
    assert again.sections == info.sections


# --- finding 6: zip safety comes before any member is inflated ---------------------------

@pytest.mark.parametrize("name", ["[Content_Types].xml", "ppt/slides/_rels/slide1.xml.rels"])
def test_truthfully_declared_2_gib_part_is_rejected_before_inflation(valid, two_gib_zeros, monkeypatch, name):
    calls = []

    def no_inflate(*a, **k):
        calls.append(a[1].filename)
        raise AssertionError("inflated before the zip-safety checks")

    monkeypatch.setattr(M, "_inflate", no_inflate)
    # 2 GiB - 1 is the largest size a non-ZIP64 header can declare.
    data = with_raw_member(rezip(valid, drop={name}), name, two_gib_zeros, 2 * GiB - 1, 0)
    rejects(data, UNPACKED)
    assert calls == []


def _ct_add(data, override):
    types = member(data, "[Content_Types].xml").decode()
    return types.replace("</Types>", override + "</Types>").encode()


def _rels_add(data, part, rel):
    return member(data, part).decode().replace("</Relationships>", rel + "</Relationships>").encode()


def test_rule_order_names_before_macros_before_links_before_layouts(valid):
    vba = {"ppt/vbaProject.bin": b"x"}
    ext = {SLIDE_RELS: _rels_add(valid, SLIDE_RELS, f'<Relationship Id="rId99" Type="{REL}hyperlink" '
                                                    'Target="http://a.example/" TargetMode="External"/>')}
    rejects(rezip(valid, add={**vba, "../x": b"x"}), NAMES)
    rejects(rezip(valid, add=vba, replace=ext), MACROS)
    no_layout = save(_only_layouts(["Blank"]))
    rejects(rezip(no_layout, add={"ppt/media/_rels/i.png.rels": _rels_add(
        valid, SLIDE_RELS, f'<Relationship Id="rId99" Type="{REL}image" Target="http://a/x.png" '
                           'TargetMode="External"/>')}), EXTERNAL)
    rejects(with_raw_member(valid, "ppt/embeddings/o.bin", b"x" * 10, 11, 0, zipfile.ZIP_STORED), MACROS)


# --- finding 2: macros hidden from name and byte checks ----------------------------------

def _main_type(data, new_type: str, encoding="utf-8"):
    types = member(data, "[Content_Types].xml").decode().replace(MAIN_CT, new_type)
    if encoding != "utf-8":
        types = types.replace('encoding="UTF-8"', f'encoding="{encoding.upper()}"')
    return rezip(data, replace={"[Content_Types].xml": types.encode(encoding)})


@pytest.mark.parametrize("new_type,encoding", [
    ("application/vnd.ms-powerpoint.presentation.macro&#69;nabled.main+xml", "utf-8"),
    ("application/vnd.ms-powerpoint.presentation.macro&#x45;nabled.main+xml", "utf-8"),
    ("application/vnd.ms-powerpoint.presentation.MACROENABLED.main+xml", "utf-8"),
    ("application/vnd.ms-powerpoint.presentation.macroEnabled.main+xml", "utf-32"),
    ("application/vnd.ms-powerpoint.presentation.macro&#69;nabled.main+xml", "utf-16"),
], ids=["dec-ref", "hex-ref", "upper", "utf-32", "utf-16-ref"])
def test_macro_enabled_main_type_cannot_hide(valid, new_type, encoding):
    rejects(_main_type(valid, new_type, encoding), MACROS)


@pytest.mark.parametrize("part,ctype", [
    ("ppt/macros.dat", "application/vnd.ms-office.vbaProject"),
    ("ppt/media/ole1.bin", "application/vnd.openxmlformats-officedocument.oleObject"),
    ("ppt/media/ax1.xml", "application/vnd.ms-office.activeX+xml"),
    ("ppt/media/ax1.bin", "application/vnd.ms-office.activeX"),
    ("ppt/media/data.bin", "application/vnd.ms-office.vbaProjectSignature"),
    ("ppt/media/data2.bin", "application/vnd.ms-office.vba&#80;roject"),
])
def test_macro_or_object_content_type_on_any_part_name_is_rejected(valid, part, ctype):
    override = f'<Override PartName="/{part}" ContentType="{ctype}"/>'
    rejects(rezip(valid, add={part: b"\xd0\xcf\x11\xe0"}, replace={"[Content_Types].xml": _ct_add(valid, override)}),
            MACROS)


def test_macro_content_type_as_a_default_extension_is_rejected(valid):
    rejects(rezip(valid, add={"ppt/media/m.dat": b"x"}, replace={"[Content_Types].xml": _ct_add(
        valid, '<Default Extension="dat" ContentType="application/vnd.ms-office.vbaProject"/>')}), MACROS)


@pytest.mark.parametrize("reltype", [
    "http://schemas.microsoft.com/office/2006/relationships/vbaProject",
    REL + "oleObject", REL + "control", REL + "package",
    "http://schemas.microsoft.com/office/2006/relationships/activeXControlBinary",
    REL + "ole&#79;bject",
])
def test_macro_or_object_relationship_type_is_rejected_whatever_the_target_name(valid, reltype):
    rel = f'<Relationship Id="rId901" Type="{reltype}" Target="../media/pic.png"/>'
    rejects(rezip(valid, add={"ppt/media/pic.png": b"\x89PNG"}, replace={LAYOUT_RELS: _rels_add(valid, LAYOUT_RELS, rel)}),
            MACROS)


def test_ordinary_relationship_and_content_types_still_pass(branded):
    assert validate_template_pptx(branded, LIMIT).slide_count == 1


# --- finding 3: DTDs ------------------------------------------------------------------------

def _prolog(data, part, prolog, encoding="utf-8"):
    x = member(data, part).decode()
    x = x.replace("?>", "?>" + prolog, 1)
    if encoding != "utf-8":
        x = x.replace('encoding="UTF-8"', f'encoding="{encoding.upper()}"')
    return rezip(data, replace={part: x.encode(encoding)})


@pytest.mark.parametrize("part,prolog,encoding", [
    (SLIDE_RELS, '<!DOCTYPE Relationships [<!ATTLIST Relationship TargetMode CDATA "External">]>', "utf-8"),
    (SLIDE_RELS, '<!DOCTYPE Relationships [<!ENTITY e "External">]>', "utf-8"),
    ("[Content_Types].xml", "<!DOCTYPE Types>", "utf-8"),
    (SLIDE, '<!DOCTYPE p:sld [<!ENTITY a "aaaa">]>', "utf-8"),
    (SLIDE, '<!DOCTYPE p:sld [<!ENTITY a "aaaa">]>', "utf-16"),
    ("ppt/presentation.xml", '<!DOCTYPE p SYSTEM "http://127.0.0.1:9/dtd">', "utf-8"),
    ("ppt/theme/theme1.xml", '<!DOCTYPE a:theme [<!ENTITY % r SYSTEM "file:///etc/passwd"> %r;]>', "utf-8"),
], ids=["attlist-default", "entity", "content-types", "slide", "slide-utf16", "external-dtd", "param-entity"])
def test_any_xml_part_with_a_doctype_is_rejected(valid, part, prolog, encoding):
    rejects(_prolog(valid, part, prolog, encoding), DTD)


def test_xml_part_named_otherwise_but_typed_xml_is_checked_for_a_doctype(valid):
    part = "ppt/media/data.bin"
    override = f'<Override PartName="/{part}" ContentType="application/xml"/>'
    rejects(rezip(valid, add={part: b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "b">]><r/>'},
                  replace={"[Content_Types].xml": _ct_add(valid, override)}), DTD)


@pytest.mark.parametrize("target", ["http://attacker.example/x.png", "file:///etc/passwd", "//host/share/x.png",
                                    "\\\\host\\share\\x.png", "HTTPS://a.example/"])
def test_internal_relationship_with_an_absolute_target_is_external(valid, target):
    rel = f'<Relationship Id="rId99" Type="{REL}image" Target="{target}"/>'
    rejects(rezip(valid, replace={SLIDE_RELS: _rels_add(valid, SLIDE_RELS, rel)}), EXTERNAL)


# --- finding 4: nothing but TemplateUploadError gets out ---------------------------------------

def _sub(data, part, find, repl):
    x = member(data, part).decode()
    assert find in x, (part, find)
    return rezip(data, replace={part: x.replace(find, repl, 1).encode()})


L2 = "ppt/slideLayouts/slideLayout2.xml"


@pytest.fixture(scope="module")
def broken_after_open(valid):
    p = member(valid, "ppt/presentation.xml").decode()
    rid = re.search(r'<p:sldId [^>]*r:id="(rId\d+)"', p).group(1)
    return {
        "ph idx abc": _sub(valid, L2, 'idx="1"', 'idx="abc"'),
        "ph idx huge": _sub(valid, L2, 'idx="1"', 'idx="99999999999999999999"'),
        "ph type bogus on layout": _sub(valid, L2, '<p:ph type="title"/>', '<p:ph type="bogus"/>'),
        "ph type bogus on slide": _sub(valid, SLIDE, '<p:ph type="title"/>', '<p:ph type="bogus"/>'),
        "cNvPr id x": _sub(valid, SLIDE, '<p:cNvPr id="2"', '<p:cNvPr id="x"'),
        "cNvPr id missing": _sub(valid, SLIDE, '<p:cNvPr id="2"', "<p:cNvPr"),
        "docx root": rezip(valid, replace={"ppt/presentation.xml": b'<?xml version="1.0"?><w:document '
                                           b'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'}),
        "sldId to missing rel": _sub(valid, "ppt/presentation.xml", f'r:id="{rid}"', 'r:id="rId777"'),
        "slide rel to missing part": _sub(valid, "ppt/_rels/presentation.xml.rels", 'Target="slides/slide1.xml"',
                                          'Target="slides/slide9.xml"'),
        "content types missing": rezip(valid, drop={"[Content_Types].xml"}),
        "content types garbage": rezip(valid, replace={"[Content_Types].xml": b"\x00\xff garbage"}),
        "deep nesting": _sub(valid, SLIDE, "<a:t>Scope</a:t>", "<a:t>Scope</a:t>" + "<x>" * 10000 + "</x>" * 10000),
        "txBody renamed": _sub(valid, SLIDE, "<p:txBody>", "<p:txBodyX>"),
    }


KNOWN = {NOT_PPTX, TOO_LARGE, ENCRYPTED, TOO_MANY, UNPACKED, BOMB, NAMES, MACROS, EXTERNAL, NO_LAYOUT, NOTHING,
         SCANNED, DAMAGED, DTD, XML_TOO_LARGE}


def test_malformed_parts_after_open_only_ever_give_a_safe_error(broken_after_open):
    for label, data in broken_after_open.items():
        try:
            validate_template_pptx(data, LIMIT)
        except TemplateUploadError as e:
            assert str(e) in KNOWN, (label, str(e))
            assert e.__cause__ is None and e.__suppress_context__, label
        # Some of these are still a usable template (python-pptx tolerates them); that is fine.


def test_unexpected_internal_errors_become_the_safe_message(valid, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret /srv/path detail")
    monkeypatch.setattr(M, "_slide_sections", boom)
    err = rejects(valid, NOT_PPTX)
    assert "secret" not in str(err)


@pytest.mark.parametrize("exc", [RuntimeError("x /etc"), TypeError("t"), KeyError("k"), OSError("disk"),
                                 MemoryError(), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")], ids=repr)
def test_scanner_errors_of_any_type_are_safe(valid, monkeypatch, exc):
    def scanner(data):
        raise exc
    monkeypatch.setattr(scan, "scan_upload", scanner)
    rejects(valid, SCANNED)


# --- finding 5: bounded work ---------------------------------------------------------------------

def _many_shapes(valid, n):
    rnd = __import__("random").Random(1)
    shapes = "".join(
        f'<p:sp><p:nvSpPr><p:cNvPr id="{i + 10}" name="T{i}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr/>'
        f'<p:txBody><a:bodyPr/><a:p><a:r><a:t>{rnd.getrandbits(32):08x}</a:t></a:r></a:p></p:txBody></p:sp>'
        for i in range(n))
    return _sub(valid, SLIDE, "</p:spTree>", shapes + "</p:spTree>")


def test_slide_with_many_text_shapes_is_bounded(valid):
    # 8,000 shapes (~88k elements): under the per-part element cap set after review 2.
    data = _many_shapes(valid, 8_000)
    assert zipfile.ZipFile(io.BytesIO(data)).getinfo(SLIDE).file_size > 1 * MiB
    t = time.perf_counter()
    info = validate_template_pptx(data, LIMIT)
    assert time.perf_counter() - t < 4.0
    assert len(info.sections[0]["prompt"]) == 500


def test_a_single_xml_part_over_the_byte_cap_is_rejected_before_inflation(valid, monkeypatch):
    monkeypatch.setattr(M, "_inflate", lambda *a: (_ for _ in ()).throw(AssertionError("inflated")))
    big = rezip(valid, tweak=forge(SLIDE, M.MAX_XML_PART + 1, MiB))
    rejects(big, XML_TOO_LARGE)


def test_xml_size_limits_at_the_boundary():
    def entries(*named_sizes):
        out = []
        for name, size in named_sizes:
            zi = zipfile.ZipInfo(name)
            zi.file_size, zi.compress_size = size, size
            out.append(zi)
        return out
    part, total = M.MAX_XML_PART, M.MAX_XML_TOTAL
    k = total // part
    M._check_xml_sizes(entries(("a.xml", part), ("b.bin", 50 * MiB)), set())
    M._check_xml_sizes(entries(*[(f"s{i}.xml", part) for i in range(k)]), set())          # exactly the total
    for bad, typed in ((entries(("a.xml", part + 1)), set()),
                       (entries(("a.RELS", part + 1)), set()),
                       (entries(("data.bin", part + 1)), {"data.bin"}),                        # typed as XML
                       (entries(*[(f"s{i}.xml", part) for i in range(k)], ("t.xml", 1)), set())):
        with pytest.raises(TemplateUploadError, match="too large to process"):
            M._check_xml_sizes(bad, typed)


def test_slide_scan_is_capped_but_slide_count_is_real():
    data = deck(*[(None, f"b{i}") for i in range(M.MAX_SLIDES_SCANNED + 5)], ("Late title", "x"))
    info = validate_template_pptx(data, LIMIT)
    assert info.slide_count == M.MAX_SLIDES_SCANNED + 6
    assert "Late title" not in [s["title"] for s in info.sections]  # past the scan cap: layouts used


# --- finding 7: invisible and control characters ----------------------------------------------------

BAD_CATEGORIES = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}


def _clean_text(s):
    return not any(unicodedata.category(ch) in BAD_CATEGORIES for ch in s)


def test_titles_and_prompts_are_free_of_control_bidi_and_zero_width(valid):
    dirty = _sub(valid, SLIDE, "<a:t>Scope</a:t>", "<a:t>Sc_x0007_ope&#x202E;evil&#x200B;&#x85;B&#x9B;C&#x2028;D</a:t>")
    dirty = _sub(dirty, SLIDE, "<a:t>What we need</a:t>", "<a:t>bo&#x2066;dy&#xFEFF;_x001B_[31m</a:t>")
    info = validate_template_pptx(dirty, LIMIT)
    s = info.sections[0]
    assert _clean_text(s["title"]) and _clean_text(s["prompt"])
    # Control and separator characters become a space; format characters (bidi, zero width, BOM) vanish.
    assert s["title"] == "Sc opeevil B C D" and s["prompt"] == "body [31m"


def test_title_of_only_bidi_controls_is_blank(valid):
    data = _sub(valid, SLIDE, "<a:t>Scope</a:t>", "<a:t>&#x202E;&#x2066;</a:t>")
    assert [s["title"] for s in validate_template_pptx(data, LIMIT).sections] == ["Pricing"]


def test_layout_names_are_cleaned_and_capped_at_200(valid):
    data = _sub(valid, L2, 'name="Title and Content"', 'name="Ti&#x202E;tle&#x2028;and&#9;Content' + "x" * 300 + '"')
    info = validate_template_pptx(data, LIMIT)
    name = info.layout_names[1]
    assert name.startswith("Title and Content") and len(name) == 200 and _clean_text(name)
    assert all(_clean_text(n) and len(n) <= 200 for n in info.layout_names)


def test_layout_fallback_section_titles_are_cleaned(valid):
    prs = _only_layouts(["Title and Content"])
    prs.slide_layouts[0]._element.cSld.set("name", "Brand\u202e \u200bDeck")
    info = validate_template_pptx(save(prs), LIMIT)
    assert info.sections == [{"title": "Brand Deck", "prompt": "Describe brand deck"}]


def test_no_message_carries_details_for_the_review_fixtures(valid, broken_after_open, two_gib_zeros):
    files = list(broken_after_open.values()) + [
        with_raw_member(valid, "ppt/media/pad.bin", two_gib_zeros, 1000, binascii.crc32(bytes(1000))),
        _prolog(valid, SLIDE_RELS, '<!DOCTYPE Relationships [<!ATTLIST Relationship TargetMode CDATA "External">]>'),
        _main_type(valid, "application/vnd.ms-powerpoint.presentation.macro&#69;nabled.main+xml"),
    ]
    for data in files:
        try:
            validate_template_pptx(data, LIMIT)
        except TemplateUploadError as e:
            msg = str(e)
            assert msg in KNOWN
            for leak in ("/", "\\", "etc", "passwd", "vba", "Error", "zip file", "rId", ".xml", "line", "idx"):
                assert leak not in msg, (leak, msg)


def _text_shape(i, text=""):
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{i + 1000}" name="F{i}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr/><p:txBody><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>')


def test_text_and_titles_past_the_shape_cap_are_not_read(valid):
    cap = M.MAX_SHAPES_PER_SLIDE
    # Slide 1: title and body first, then cap empty shapes, then text that must not be read.
    late = "".join(_text_shape(i) for i in range(cap)) + _text_shape(cap, "LATE")
    data = _sub(valid, SLIDE, "</p:spTree>", late + "</p:spTree>")
    # Slide 2: cap empty shapes BEFORE its title placeholder, so its title is past the cap.
    s2 = "ppt/slides/slide2.xml"
    x = member(data, s2).decode()
    head = re.search(r"<p:grpSpPr\s*/>|</p:grpSpPr>", x).end()
    x = x[:head] + "".join(_text_shape(i) for i in range(cap)) + x[head:]
    data = rezip(data, replace={s2: x.encode()})
    full = Presentation(io.BytesIO(data))
    assert "LATE" in [sh.text_frame.text for sh in full.slides[0].shapes if sh.has_text_frame]
    assert full.slides[1].shapes.title.text_frame.text == "Pricing"
    info = validate_template_pptx(data, LIMIT)
    assert info.sections == [{"title": "Scope", "prompt": "What we need"}]


@pytest.mark.parametrize("dup", ["[Content_Types].xml", "ppt/slides/slide1.xml", "PPT/Slides/Slide1.xml"])
def test_duplicate_member_names_are_rejected(valid, dup):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns about the duplicate it is asked to write
        data = rezip(valid, tweak=lambda zf: zf.writestr(dup, member(valid, "[Content_Types].xml")))
    rejects(data, NAMES)


def test_repacked_package_drops_what_the_upload_carried_around_its_parts(valid):
    src = zipfile.ZipFile(io.BytesIO(valid))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.comment = b"carried along"
        for i in src.infolist():
            zi = zipfile.ZipInfo(i.filename, date_time=i.date_time)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.extra = struct.pack("<HH", 0xCAFE, 4) + b"evil"
            zf.writestr(zi, src.read(i.filename))
    upload = out.getvalue()
    info = validate_template_pptx(upload, LIMIT)
    repacked = zipfile.ZipFile(io.BytesIO(info.data))
    assert zipfile.ZipFile(io.BytesIO(upload)).comment == b"carried along"
    assert repacked.comment == b"" and b"evil" not in info.data and b"carried along" not in info.data
    assert all(i.extra == b"" for i in repacked.infolist())


def test_layout_placeholder_scan_is_capped(valid):
    cap = M.MAX_SHAPES_PER_SLIDE
    footers = "".join(
        f'<p:sp><p:nvSpPr><p:cNvPr id="{i + 500}" name="F{i}"/><p:cNvSpPr/><p:nvPr><p:ph type="ftr" '
        f'idx="{i + 500}"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>' for i in range(cap))
    x = member(valid, L2).decode()
    title_end = x.index("</p:sp>") + len("</p:sp>")  # the title placeholder is the first shape
    data = rezip(valid, replace={L2: (x[:title_end] + footers + x[title_end:]).encode()})
    layout = Presentation(io.BytesIO(data)).slide_layouts[1]
    assert layout.name == "Title and Content" and len(list(layout.placeholders)) > cap
    assert not template_pptx.has_title_and_body(layout)  # its body is past the cap
    assert template_pptx.has_title_and_body(Presentation(io.BytesIO(valid)).slide_layouts[1])


# =====================================================================================
# After review 2: dense XML inside the caps, add-ins, typed XML, reader compatibility.
# =====================================================================================

import json
import os
import subprocess
import sys

ADDINS = M.MSG_ADDINS
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SLIDE_CT = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"

_MEASURE = r"""
import json, sys, time
from backend.ingest.template_pptx import validate_template_pptx, TemplateUploadError

def kib(key):
    for line in open("/proc/self/status"):
        if line.startswith(key + ":"):
            return int(line.split()[1])

data = open(sys.argv[1], "rb").read()
with open("/proc/self/clear_refs", "w") as f:  # reset the high-water mark to the current RSS
    f.write("5")
base = kib("VmRSS")
t = time.perf_counter()
try:
    info = validate_template_pptx(data, 25 * 1024 * 1024)
    out = {"ok": True, "titles": [s["title"] for s in info.sections][:3]}
except TemplateUploadError as e:
    out = {"ok": False, "msg": str(e)}
out["seconds"] = time.perf_counter() - t
out["rss_mib"] = (kib("VmHWM") - base) / 1024
print(json.dumps(out))
"""


def measure_in_fresh_process(data, tmp_path):
    """Validate in a new interpreter and report its peak RSS growth, lxml's C
    allocations included (tracemalloc misses them). Not ru_maxrss: on Linux a child
    inherits the forking parent's high-water mark, so under pytest every delta would
    read 0. The peak is reset through /proc/self/clear_refs and read from VmHWM."""
    path = tmp_path / "upload.pptx"
    path.write_bytes(data)
    p = subprocess.run([sys.executable, "-c", _MEASURE, str(path)], cwd=PROJECT_ROOT, capture_output=True,
                       text=True, timeout=300, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def dense_deck(kind: str, n_slides: int, xml_bytes: int) -> bytes:
    """The reviewer's shapes: `n_slides` slides of about `xml_bytes` XML each, made of
    empty paragraphs in the body ("densexml") or one-letter paragraphs in the title
    ("densetitle"), salted with random text so the compression ratio stays legal."""
    base = deck(("Scope", "body"))
    src = zipfile.ZipFile(io.BytesIO(base))
    sld = src.read(SLIDE).decode()
    if kind == "densexml":
        filler = "<a:p/>" * ((xml_bytes - len(sld)) // 6)
        i = sld.rindex("</p:txBody>")
    else:
        filler = "<a:p><a:r><a:t>x</a:t></a:r></a:p>" * ((xml_bytes - len(sld)) // 34)
        i = sld.index("</p:txBody>")
    salt = "<a:p><a:r><a:t>" + __import__("base64").b64encode(os.urandom(xml_bytes // 80 + 1000)).decode() \
        + "</a:t></a:r></a:p>"
    body = (sld[:i] + filler + sld[i:]).encode()
    j = body.rindex(b"</p:txBody>")
    body = body[:j] + salt.encode() + body[j:]
    pres = src.read("ppt/presentation.xml").decode()
    prels = src.read("ppt/_rels/presentation.xml.rels").decode()
    ct = src.read("[Content_Types].xml").decode()
    pres = pres.replace("</p:sldIdLst>", "".join(
        f'<p:sldId id="{300 + k}" r:id="rId{900 + k}"/>' for k in range(2, n_slides + 1)) + "</p:sldIdLst>")
    prels = prels.replace("</Relationships>", "".join(
        f'<Relationship Id="rId{900 + k}" Type="{REL}slide" Target="slides/slide{k}.xml"/>'
        for k in range(2, n_slides + 1)) + "</Relationships>")
    ct = ct.replace("</Types>", "".join(
        f'<Override PartName="/ppt/slides/slide{k}.xml" ContentType="{SLIDE_CT}"/>'
        for k in range(2, n_slides + 1)) + "</Types>")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for info in src.infolist():
            b = {SLIDE: body, "ppt/presentation.xml": pres.encode(), "[Content_Types].xml": ct.encode(),
                 "ppt/_rels/presentation.xml.rels": prels.encode()}.get(info.filename, src.read(info.filename))
            zf.writestr(info.filename, b)
        for k in range(2, n_slides + 1):
            zf.writestr(f"ppt/slides/slide{k}.xml", body)
            zf.writestr(f"ppt/slides/_rels/slide{k}.xml.rels", src.read(SLIDE_RELS))
        zf.writestr("ppt/media/rnd.bin", os.urandom(n_slides * xml_bytes // 90 + 1000))  # overall ratio <= 100
    return out.getvalue()


@pytest.mark.parametrize("kind,n", [("densexml", 1), ("densexml", 6), ("densetitle", 1), ("densetitle", 6)])
def test_reviewer_dense_xml_decks_are_rejected_fast_and_small(tmp_path, kind, n):
    data = dense_deck(kind, n, 10 * MiB - 200_000)
    infos = zipfile.ZipFile(io.BytesIO(data)).infolist()
    assert all(i.file_size <= 100 * i.compress_size or i.file_size < MiB for i in infos)  # no zip rule fires
    r = measure_in_fresh_process(data, tmp_path)
    assert r == {**r, "ok": False, "msg": XML_TOO_LARGE}
    assert r["seconds"] < 0.5, r   # measured: about 0.0005 s
    assert r["rss_mib"] < 20, r    # measured: about 0 MiB (rejected on the declared sizes)


@pytest.mark.parametrize("kind,n", [("densexml", 1), ("densexml", 6), ("densetitle", 1), ("densetitle", 4)])
def test_dense_xml_just_under_the_byte_caps_is_stopped_by_the_element_cap(tmp_path, kind, n):
    # ~4 MiB slides of empty or one-letter paragraphs: up to ~700k elements each.
    data = dense_deck(kind, n, M.MAX_XML_PART - 200_000)
    sizes = [i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist() if i.filename.startswith(SLIDE[:-5])]
    assert max(sizes) <= M.MAX_XML_PART and sum(sizes) <= M.MAX_XML_TOTAL  # the byte caps let it through
    r = measure_in_fresh_process(data, tmp_path)
    assert r == {**r, "ok": False, "msg": XML_TOO_LARGE}
    assert r["seconds"] < 1.0, r
    assert r["rss_mib"] < 40, r


def _slide_elements_for(target_elements, kind):
    per = 1 if kind == "densexml" else 4  # elements per filler paragraph
    return target_elements * (6 if kind == "densexml" else 34) // per


@pytest.mark.parametrize("kind", ["densexml", "densetitle"])
def test_densest_deck_inside_the_element_caps_is_bounded_in_time_and_memory(tmp_path, kind):
    # As many slides as fit under the total element cap, each just under the per-part cap.
    per_part = M.MAX_XML_ELEMENTS_PART - 2000
    n = (M.MAX_XML_ELEMENTS_TOTAL - 10_000) // per_part
    data = dense_deck(kind, n, _slide_elements_for(per_part, kind))
    r = measure_in_fresh_process(data, tmp_path)
    assert r["ok"] is True, r
    assert r["seconds"] < 2.0, r   # measured: about 0.18 s
    assert r["rss_mib"] < 120, r   # measured: about 43 MiB
    if kind == "densetitle":
        assert len(r["titles"][0]) <= 200 and r["titles"][0].startswith("Scope x x x")


def _part_with_elements(n: int) -> bytes:
    return b'<?xml version="1.0"?><r>' + b"<a/>" * (n - 1) + b"</r>"


def test_element_cap_per_part_at_the_boundary(valid):
    cap = M.MAX_XML_ELEMENTS_PART
    assert validate_template_pptx(rezip(valid, add={"docProps/extra.xml": _part_with_elements(cap)}), LIMIT)
    rejects(rezip(valid, add={"docProps/extra.xml": _part_with_elements(cap + 1)}), XML_TOO_LARGE)


def test_element_cap_for_all_parts_together(valid):
    n = M.MAX_XML_ELEMENTS_TOTAL // M.MAX_XML_ELEMENTS_PART + 1
    add = {f"docProps/extra{i}.xml": _part_with_elements(M.MAX_XML_ELEMENTS_PART - 10) for i in range(n)}
    rejects(rezip(valid, add=add), XML_TOO_LARGE)


def test_element_cap_counts_typed_xml_parts(valid):
    part = "ppt/media/data.bin"
    override = f'<Override PartName="/{part}" ContentType="application/xml"/>'
    rejects(rezip(valid, add={part: _part_with_elements(M.MAX_XML_ELEMENTS_PART + 1)},
                  replace={"[Content_Types].xml": _ct_add(valid, override)}), XML_TOO_LARGE)


def test_text_is_read_lazily_with_a_budget(valid, monkeypatch):
    # A title of 20,000 paragraphs: python-pptx's .text would join them all first.
    paras = "<a:p><a:r><a:t>x</a:t></a:r></a:p>" * 20_000  # 80k elements: under the part cap
    x = member(valid, SLIDE).decode()
    i = x.index("</p:txBody>")
    data = rezip(valid, replace={SLIDE: (x[:i] + paras + x[i:]).encode()})
    from pptx.text.text import TextFrame
    monkeypatch.setattr(TextFrame, "text", property(lambda self: (_ for _ in ()).throw(AssertionError("joined"))))
    info = validate_template_pptx(data, LIMIT)
    assert info.sections[0]["title"].startswith("Scope x x") and len(info.sections[0]["title"]) <= 200


# --- finding 2: web add-ins and custom UI -------------------------------------------------------

WE = "http://schemas.microsoft.com/office/webextensions/"
WE_REL = "http://schemas.microsoft.com/office/2011/relationships/"


def test_office_web_add_in_is_rejected(valid):
    tp = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><wetp:taskpanes xmlns:wetp="' + WE.encode()
          + b'taskpanes/2010/11"/>')
    we = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><we:webextension xmlns:we="' + WE.encode()
          + b'webextension/2010/11" id="{1}"><we:reference id="wa1" version="1.0.0.0" '
          b'store="https://addins.attacker.example/catalog" storeType="SPCatalog"/></we:webextension>')
    data = rezip(valid, add={"ppt/webextensions/taskpanes.xml": tp, "ppt/webextensions/webextension1.xml": we},
                 replace={"_rels/.rels": _rels_add(valid, "_rels/.rels", f'<Relationship Id="rId99" '
                          f'Type="{WE_REL}webextensiontaskpanes" Target="ppt/webextensions/taskpanes.xml"/>')})
    rejects(data, ADDINS)


@pytest.mark.parametrize("name", ["ppt/webextensions/x.xml", "PPT/WebExtensions/x.xml", "customUI/customUI.xml",
                                  "customUI/customUI14.xml", "CustomUI/_rels/customUI.xml.rels"])
def test_add_in_and_custom_ui_parts_are_rejected_by_name(valid, name):
    rejects(rezip(valid, add={name: b"<x/>"}), ADDINS)


@pytest.mark.parametrize("reltype", [
    WE_REL + "webextensiontaskpanes", WE_REL + "webextension",
    "http://schemas.microsoft.com/office/2006/relationships/ui/extensibility",
    "http://schemas.microsoft.com/office/2007/relationships/ui/extensibility",
    "http://schemas.microsoft.com/office/2007/relationships/ui/customUI",
])
def test_add_in_relationship_types_are_rejected(valid, reltype):
    rel = f'<Relationship Id="rId99" Type="{reltype}" Target="ppt/media/pic.png"/>'
    rejects(rezip(valid, add={"ppt/media/pic.png": b"\x89PNG"},
                  replace={"_rels/.rels": _rels_add(valid, "_rels/.rels", rel)}), ADDINS)


@pytest.mark.parametrize("ctype", ["application/vnd.ms-office.webextension+xml",
                                   "application/vnd.ms-office.webextensiontaskpanes+xml",
                                   "application/vnd.ms-office.customUI+xml"])
def test_add_in_content_types_are_rejected(valid, ctype):
    override = f'<Override PartName="/ppt/media/a.xml" ContentType="{ctype}"/>'
    rejects(rezip(valid, add={"ppt/media/a.xml": b"<x/>"}, replace={"[Content_Types].xml": _ct_add(valid, override)}),
            ADDINS)


# --- finding 6 and N09: XML typed with parameters or by a Default extension -------------------------

@pytest.mark.parametrize("ctype", ["text/xml; charset=utf-8", "APPLICATION/XML ;q=1", "image/svg+xml;charset=utf-8",
                                   "application/vnd.custom+XML; v=2"])
def test_xml_content_type_with_parameters_is_checked_for_a_doctype(valid, ctype):
    part = "ppt/media/data.bin"
    override = f'<Override PartName="/{part}" ContentType="{ctype}"/>'
    rejects(rezip(valid, add={part: b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "b">]><r/>'},
                  replace={"[Content_Types].xml": _ct_add(valid, override)}), DTD)


def test_slide_typed_only_by_a_default_extension_is_checked_for_a_doctype(valid):
    s = member(valid, SLIDE).decode().replace("?>", '?><!DOCTYPE p:sld [<!ATTLIST p:sld show CDATA "0">]>', 1)
    pr = member(valid, "ppt/_rels/presentation.xml.rels").decode().replace("slides/slide1.xml", "slides/slide1.dat")
    ct = member(valid, "[Content_Types].xml").decode().replace(
        f'<Override PartName="/ppt/slides/slide1.xml" ContentType="{SLIDE_CT}"/>', "")
    ct = ct.replace("</Types>", f'<Default Extension="DAT" ContentType="{SLIDE_CT}"/></Types>')
    src, out = zipfile.ZipFile(io.BytesIO(valid)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for i in src.infolist():
            n, b = i.filename, src.read(i.filename)
            n, b = {SLIDE: ("ppt/slides/slide1.dat", s.encode()),
                    SLIDE_RELS: ("ppt/slides/_rels/slide1.dat.rels", b),
                    "ppt/_rels/presentation.xml.rels": (n, pr.encode()),
                    "[Content_Types].xml": (n, ct.encode())}.get(n, (n, b))
            zf.writestr(n, b)
    data = out.getvalue()
    assert type(Presentation(io.BytesIO(data)).slides[0].part).__name__ == "SlidePart"  # python-pptx parses it
    rejects(data, DTD)


# --- N21: what _clean drops ---------------------------------------------------------------------------

def test_private_unassigned_and_escaped_surrogates_never_reach_a_title(valid):
    data = _sub(valid, SLIDE, "<a:t>Scope</a:t>", "<a:t>A&#xE000;B&#x378;C_xD800_D_xDFFF_E</a:t>")
    title = validate_template_pptx(data, LIMIT).sections[0]["title"]
    assert title == "ABCDE"
    title.encode("utf-8")  # no lone surrogate


# --- N01, N06, N07: the bounded reader --------------------------------------------------------------

def test_bytes_hidden_after_a_stream_ending_exactly_at_a_chunk_boundary_are_rejected(valid):
    for n in range(65400, 65536):
        body = os.urandom(n)
        c = zlib.compressobj(0, zlib.DEFLATED, -15)
        stream = c.compress(body) + c.flush()
        if len(stream) == 64 * 1024:
            break
    assert len(stream) == 64 * 1024
    rejects(with_raw_member(valid, "ppt/media/r.bin", stream + os.urandom(1024), len(body), binascii.crc32(body)),
            DAMAGED)
    assert validate_template_pptx(with_raw_member(valid, "ppt/media/r.bin", stream, len(body),
                                                  binascii.crc32(body)), LIMIT)


def test_local_extra_field_longer_than_the_central_one_is_read_correctly(valid):
    # Info-ZIP writes a 13-byte "UT" extra in the local header and a 9-byte one centrally.
    body = b"<x>" + b"y" * 3000 + b"</x>"
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    stream = c.compress(body) + c.flush()

    def tweak(zf):
        zi = zipfile.ZipInfo("docProps/ut.xml")
        zi.compress_type, zi.file_size, zi.compress_size, zi.CRC = zipfile.ZIP_DEFLATED, len(body), len(stream), \
            binascii.crc32(body)
        zi.extra = struct.pack("<HHBIII", 0x5455, 13, 7, 1, 2, 3)
        zi.header_offset = zf.fp.tell()
        zf.fp.write(zi.FileHeader(False))
        zf.fp.write(stream)
        zi.extra = struct.pack("<HHBII", 0x5455, 9, 7, 1, 2)
        zf.filelist.append(zi)
        zf.NameToInfo[zi.filename] = zi
        zf.start_dir = zf.fp.tell()
    data = rezip(valid, tweak=tweak)
    assert len(zipfile.ZipFile(io.BytesIO(data)).getinfo("docProps/ut.xml").extra) == 13  # central: 4 + 9 (local: 4 + 13)
    info = validate_template_pptx(data, LIMIT)
    assert zipfile.ZipFile(io.BytesIO(info.data)).read("docProps/ut.xml") == body


def test_cp437_member_name_without_the_utf8_flag_is_read_correctly(valid):
    placeholder, real = "ppt/media/X.png", "ppt/media/é.png"
    data = rezip(valid, add={placeholder: b"\x89PNG data"})
    assert data.count(placeholder.encode()) == 2 and len(real.encode("cp437")) == len(placeholder)
    data = data.replace(placeholder.encode(), real.encode("cp437"))
    zi = zipfile.ZipFile(io.BytesIO(data)).getinfo(real)
    assert not zi.flag_bits & 0x800
    info = validate_template_pptx(data, LIMIT)
    assert zipfile.ZipFile(io.BytesIO(info.data)).read(real) == b"\x89PNG data"


# --- B11: python-pptx opens the repacked bytes --------------------------------------------------------

def test_python_pptx_is_given_the_repacked_bytes(valid, monkeypatch):
    upload = rezip(valid, tweak=lambda zf: setattr(zf, "comment", b"carried along"))
    seen = []
    real = M.Presentation

    def spy(stream):
        seen.append(stream.getvalue())
        return real(stream)

    monkeypatch.setattr(M, "Presentation", spy)
    info = validate_template_pptx(upload, LIMIT)
    assert seen == [info.data] and seen[0] != upload


def test_documented_limits_are_the_ones_enforced():
    # The module docstring and the report state these numbers; the boundary tests above
    # are written relative to the constants, so this pins the constants themselves.
    assert (M.MAX_XML_PART, M.MAX_XML_TOTAL) == (4 * MiB, 32 * MiB)
    assert (M.MAX_XML_ELEMENTS_PART, M.MAX_XML_ELEMENTS_TOTAL) == (100_000, 400_000)
    assert (M.MAX_SLIDES_SCANNED, M.MAX_SHAPES_PER_SLIDE, M.MAX_TEXT_NODES) == (300, 200, 5_000)
    for text in ("4 MiB", "32 MiB", "100,000 elements", "400,000"):
        assert text in M.__doc__


def test_text_nodes_past_the_node_cap_are_not_read(valid):
    # Empty runs add no characters, so only the node cap stops the walk before "LATE".
    runs = "<a:r><a:t></a:t></a:r>" * (M.MAX_TEXT_NODES + 500) + "<a:r><a:t>LATE</a:t></a:r>"
    data = _sub(valid, SLIDE, "<a:t>Scope</a:t>", "<a:t>Scope</a:t></a:r>" + runs + "<a:r><a:t></a:t>")
    full = Presentation(io.BytesIO(data)).slides[0].shapes.title.text_frame.text
    assert full.endswith("LATE")
    assert validate_template_pptx(data, LIMIT).sections[0]["title"] == "Scope"
