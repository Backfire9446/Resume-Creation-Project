"""Stage 7 (spec K): synthetic documents through the real pandoc conversion + template."""

import re
import types
from pathlib import Path

import pytest
from docx import Document

from app.config import settings
from app.deliverables import (
    _PLACEHOLDER_RE, _docx_text, _document_check, _link_text, _pandoc_convert, strip_comments,
)

FIX = Path(__file__).parent / "fixtures" / "documents"
TEMPLATE = Path(settings.TEMPLATES_DIR) / "resume_template.docx"

CANDIDATES = {
    "experienced": dict(
        name="MAXIMILIANO ALEJANDRO FERNÁNDEZ-OYELARAN", word_cap=900,
        contact={"location": "Austin, TX", "email": "max.fernandez@example.test",
                 "phone": "(512) 555-0147", "linkedin": "linkedin.com/in/example-maximiliano"},
    ),
    "early_career": dict(
        name="TESSA OKONKWO-BELL", word_cap=600,
        contact={"location": "Houston, TX", "email": "tessa.okonkwo@example.test",
                 "linkedin": "linkedin.com/in/example-tessa"},
    ),
}
DOCX_DOCS = ["resume", "targeted_resume", "cover_letter", "interview_prep", "score_card"]
GENERIC_PLACEHOLDER = re.compile(r"\[[^\]\n]{1,60}\]|\bTBD\b|\bTODO\b|lorem ipsum|\bX{2,}\b|<!--", re.I)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def _text(level: str, doc: str) -> str:
    ext = "html" if doc == "skills_matrix" else "md"
    return (FIX / level / f"{doc}.{ext}").read_text(encoding="utf-8")


def _convert(tmp_path, level, doc) -> Path:
    src = tmp_path / f"{level}_{doc}.md"
    src.write_text(_text(level, doc), encoding="utf-8")
    out = tmp_path / f"{level}_{doc}.docx"
    _pandoc_convert(src, out, TEMPLATE)
    return out


def _plain(s: str) -> str:
    return " ".join(s.replace("**", "").replace("’", "'").split())


def test_template_present():
    assert TEMPLATE.is_file()


@pytest.mark.parametrize("doc", DOCX_DOCS)
@pytest.mark.parametrize("level", list(CANDIDATES))
def test_docx_text_headings_and_placeholders(tmp_path, level, doc):
    cfg = CANDIDATES[level]
    md = _text(level, doc)
    docx_path = _convert(tmp_path, level, doc)
    d = Document(docx_path)
    paras = [p for p in d.paragraphs if p.text.strip()]
    texts = [_plain(p.text) for p in paras]
    # selectable text: the candidate's name is real paragraph text, not an image
    first_line = _plain(md.splitlines()[0].lstrip("# ").strip())
    assert any(first_line in t for t in texts), first_line
    # every markdown heading is a Word heading paragraph with a matching level
    expected = []
    for ln in md.splitlines():
        m = HEADING_RE.match(ln)
        if m:
            expected.append((len(m.group(1)), _plain(m.group(2))))
    assert expected or doc == "cover_letter"
    by_text = {_plain(p.text): p for p in paras}
    for level_n, title in expected:
        p = by_text.get(title)
        assert p is not None, f"heading not found in DOCX: {title!r}"
        assert p.style.name.startswith("Heading"), (title, p.style.name)
        assert p.style.name == f"Heading {level_n}", (title, p.style.name)
    # body text came through (a sample of bullet/list lines)
    body = [_plain(re.sub(r"^\s*[-*>]\s+", "", ln)) for ln in md.splitlines()
            if re.match(r"^\s*[-*]\s+\S", ln)]
    all_text = " ".join(texts)
    for b in body[:6]:
        assert b in all_text, b
    # no placeholders
    assert not _PLACEHOLDER_RE.search(all_text)
    assert not GENERIC_PLACEHOLDER.search(md), GENERIC_PLACEHOLDER.search(md)
    assert not GENERIC_PLACEHOLDER.search(all_text)
    # tables (score card) still carry real text
    if doc == "score_card":
        assert d.tables and any("Clarity" in c.text for t in d.tables for r in t.rows for c in r.cells)


@pytest.mark.parametrize("level", list(CANDIDATES))
def test_resume_length_proxy(tmp_path, level):
    cfg = CANDIDATES[level]
    for doc in ("resume", "targeted_resume"):
        d = Document(_convert(tmp_path, level, doc))
        words = sum(len(p.text.split()) for p in d.paragraphs)
        assert 150 < words <= cfg["word_cap"], (level, doc, words)


@pytest.mark.parametrize("doc", DOCX_DOCS + ["skills_matrix"])
@pytest.mark.parametrize("level", list(CANDIDATES))
def test_fixtures_pass_the_real_generation_check(level, doc):
    """The same contact/placeholder check generation applies accepts the fixture documents."""
    session = types.SimpleNamespace(discovery_data={"contact": CANDIDATES[level]["contact"]})
    check = _document_check(session)
    assert check(_text(level, doc)) is None
    # and rejects an unconfirmed email appended to it
    assert check(_text(level, doc) + "\nother.person@elsewhere.test\n") == "email"


@pytest.mark.parametrize("hidden,kind", [
    ("<other.person@elsewhere.test>", "email"),
    ('<a href="mailto:other.person@elsewhere.test">Email me</a>', "email"),
    ('<a href="mailto:other.person%40elsewhere.test">Email me</a>', "email"),
    ("other.person&#64;elsewhere.test", "email"),
    ('<a href="tel:+15125550199">Call</a>', "phone"),
])
def test_check_sees_contact_details_inside_links(hidden, kind):
    """Autolinks and mailto:/tel: targets render as contact links, so the check must see them."""
    session = types.SimpleNamespace(discovery_data={"contact": CANDIDATES["experienced"]["contact"]})
    check = _document_check(session)
    base = _text("experienced", "resume")
    assert check(base) is None
    assert check(base + "\n" + hidden + "\n") == kind


@pytest.mark.parametrize("hidden,kind", [
    # entity-encoded schemes and details
    ('<a href="&#109;&#97;&#105;&#108;&#116;&#111;&#58;other.person&#x40;elsewhere.test">x</a>', "email"),
    ("other.person&commat;elsewhere.test", "email"),
    ('<a href="&#x74;&#x65;&#x6c;:512&#x35;550199">Call</a>', "phone"),
    # percent-encoded, nested (double/triple) and mixed with entities
    ("[Write](mailto:other.person%2540elsewhere.test)", "email"),
    ("[Write](mailto:other.person%252540elsewhere.test)", "email"),
    ("[Write](mailto:other.person&#37;40elsewhere.test)", "email"),
    ("[Call](tel:%2B1%20512%20555%200199)", "phone"),
    # Markdown inline, reference-style, escaped and emphasis-split
    ("[reach me](mailto:other.person@elsewhere.test)", "email"),
    ("[reach me][c]\n\n[c]: mailto:other.person@elsewhere.test", "email"),
    ("other.person\\@elsewhere.test", "email"),
    ("other.person@**elsewhere**.test", "email"),
    ("other.person@<b></b>elsewhere.test", "email"),
    # ordinary HTTPS destinations and other attributes carrying a detail
    ("[Portfolio](https://portfolio.test/contact?email=other.person@elsewhere.test)", "email"),
    ("[Portfolio](https://portfolio.test/u/512-555-0199)", "phone"),
    ('<span title="other.person@elsewhere.test">hi</span>', "email"),
    ('<img alt="call 512.555.0199" src="x.png">', "phone"),
    # full-width / invisible-character obfuscation
    ("other.person\uff20elsewhere.test", "email"),
    ("512\u200b-555-0199", "phone"),
    # international format
    ("+44 20 7946 0958", "phone"),
    # comments: GAP notes are shown in the cover letter preview
    ("<!-- GAP: call 512-555-0199 -->", "phone"),
    ("<!-- GAP: other.person@elsewhere.test -->", "email"),
])
def test_check_sees_encoded_and_hidden_contact_details(hidden, kind):
    session = types.SimpleNamespace(discovery_data={"contact": CANDIDATES["experienced"]["contact"]})
    check = _document_check(session)
    base = _text("experienced", "resume")
    assert check(base) is None
    assert check(base + "\n" + hidden + "\n") == kind, hidden


@pytest.mark.parametrize("ok", [
    "[max.fernandez@example.test](mailto:max.fernandez@example.test)",
    "<max.fernandez@example.test>",
    "[Call](tel:+1-512-555-0147)",
    "+1 (512) 555-0147",
    "max.fernandez&#64;example.test",
    "[LinkedIn](https://linkedin.com/in/example-maximiliano)",
    "Grew revenue +30% in 2019-2023; +2.5 (2019-2023) NPS",
    "<!-- GAP: Kubernetes -->",
])
def test_check_accepts_confirmed_contact_in_any_form(ok):
    session = types.SimpleNamespace(discovery_data={"contact": CANDIDATES["experienced"]["contact"]})
    assert _document_check(session)(_text("experienced", "resume") + "\n" + ok + "\n") is None, ok


@pytest.mark.parametrize("src,expected", [
    ("<other.person@elsewhere.test>", "other.person@elsewhere.test"),
    ("<mailto:other.person@elsewhere.test>", "mailto:other.person@elsewhere.test"),
    ("[me](mailto:other.person%40elsewhere.test)", "mailto:other.person@elsewhere.test"),
    ('[me](tel:+15125550199 "Call me")', "tel:+15125550199"),
    ("[me][r]\n\n[r]: <tel:512-555-0199>", "tel:512-555-0199"),
    ('<a href="&#109;ailto:other.person&#64;elsewhere.test">x</a>', "mailto:other.person@elsewhere.test"),
    ("<a href='tel:%2B1%20512%20555%200199'>x</a>", "tel:+1 512 555 0199"),
    ('<a data-contact="other.person@elsewhere.test" href="https://ok.test">x</a>', "other.person@elsewhere.test"),
])
def test_link_text_extracts_and_decodes_destinations(src, expected):
    assert expected in _link_text(src).splitlines()


@pytest.mark.parametrize("link,kind", [
    ("[Write](mailto:other.person@elsewhere.test)", "email"),
    ("<a href='tel:5125550199'>Call</a>", "phone"),
    ("[Write](mailto:max.fernandez@example.test)", None),
    ("<a href='tel:+1-512-555-0147'>Call</a>", None),
])
def test_email_and_telephone_links_positive_and_negative(link, kind):
    session = types.SimpleNamespace(discovery_data={"contact": CANDIDATES["experienced"]["contact"]})
    assert _document_check(session)(_text("experienced", "resume") + "\n" + link + "\n") == kind


def test_check_keeps_omitted_fields_out():
    """Phone omitted by the candidate: even the old number (e.g. from the upload) is rejected."""
    contact = {"email": "tessa.okonkwo@example.test", "phone": "(713) 555-0110", "omitted": ["phone"]}
    check = _document_check(types.SimpleNamespace(discovery_data={"contact": contact}))
    assert check("Tessa — tessa.okonkwo@example.test") is None
    assert check("Tessa — (713) 555-0110") == "phone"
    assert check("[Call](tel:7135550110)") == "phone"


def test_docx_hyperlink_destinations_are_checked(tmp_path):
    """A link whose text is innocent still carries its destination in the DOCX rels."""
    session = types.SimpleNamespace(discovery_data={"contact": CANDIDATES["experienced"]["contact"]})
    check = _document_check(session)
    src = tmp_path / "r.md"
    src.write_text(_text("experienced", "resume") + "\n[My site](mailto:other.person@elsewhere.test)\n",
                   encoding="utf-8")
    out = tmp_path / "r.docx"
    _pandoc_convert(src, out, TEMPLATE)
    text = _docx_text(out)
    assert "elsewhere.test" in text  # the relationship target was extracted
    assert check(text) == "email"
    clean = tmp_path / "c.docx"
    _pandoc_convert(_write(tmp_path, "c.md", _text("experienced", "resume")), clean, TEMPLATE)
    assert check(_docx_text(clean)) is None


def _write(tmp_path, name, content) -> Path:
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return p


@pytest.mark.parametrize("level", list(CANDIDATES))
def test_skills_matrix_html_is_inert_and_complete(level):
    html = _text(level, "skills_matrix")
    assert "<script" not in html.lower() and "javascript:" not in html.lower()
    assert not GENERIC_PLACEHOLDER.search(strip_comments(html))
    assert html.count("<table") == html.count("</table>") >= 1
    assert re.search(r"<h2>[^<]+</h2>", html)


def test_long_name_is_not_truncated_in_docx(tmp_path):
    d = Document(_convert(tmp_path, "experienced", "resume"))
    head = d.paragraphs[0].text
    assert "FERNÁNDEZ-OYELARAN" in head and "MAXIMILIANO ALEJANDRO" in head


@pytest.mark.parametrize("kind", ["resume", "targeted_resume", "resume_stress"])
def test_early_career_resume_renders_one_complete_page(tmp_path, kind):
    """Count PDF pages from a layout engine, not DOCX metadata or a word proxy."""
    import subprocess
    from zipfile import ZipFile

    from pypdf import PdfReader

    source = FIX / "early_career" / f"{kind}.md"
    before = tmp_path / "standard.docx"
    after = tmp_path / "compact.docx"
    _pandoc_convert(source, before, TEMPLATE)
    _pandoc_convert(source, after, TEMPLATE, compact_resume=True)

    # Export changes styles only. This includes approved wording and every inline
    # run, list, and hyperlink, not just samples of visible text.
    with ZipFile(before) as standard, ZipFile(after) as compact:
        assert set(standard.namelist()) == set(compact.namelist())
        assert "word/styles.xml" in compact.namelist()
        assert standard.read("word/styles.xml") != compact.read("word/styles.xml")
        for part in standard.namelist():
            if part not in {"word/styles.xml", "docProps/core.xml"}:
                assert standard.read(part) == compact.read(part), part
    paragraphs = [p.text for p in Document(after).paragraphs if p.text.strip()]
    words = sum(len(p.split()) for p in paragraphs)
    if kind == "resume_stress":
        assert words == 550
    else:
        assert 350 <= words <= 450

    subprocess.run(
        ["soffice", f"-env:UserInstallation={(tmp_path / 'lo-profile').as_uri()}",
         "--headless", "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(tmp_path), str(after)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    pdf = PdfReader(tmp_path / "compact.pdf")
    assert len(pdf.pages) == 1
    rendered = _plain(pdf.pages[0].extract_text())
    assert "TESSA OKONKWO-BELL" in rendered
    assert "organized 6 speaker events in 2025 to 2026" in rendered


def test_early_career_writing_target_does_not_apply_to_experienced():
    from app.prompts import _resume_rules

    files = {"system_resume_rules_early_career": "early", "system_resume_rules": "experienced"}
    rules = _resume_rules(files, "early_career")
    assert "350–450 words" in rules and "600 words as the maximum" in rules
    assert "even if it needs a second page" in rules
    assert _resume_rules(files, "experienced") == "experienced"
    assert _resume_rules(files, None) == "experienced"


def test_check_rejects_unconfirmed_linkedin_and_national_phone_formats():
    contact = {"email": "tessa.okonkwo@example.test", "omitted": ["linkedin", "phone"]}
    check = _document_check(types.SimpleNamespace(discovery_data={"contact": contact}))
    assert check("Tessa | linkedin.com/in/tessa-ok") == "linkedin"
    assert check("[Profile](https://www.LinkedIn.com/in/tessa-ok)") == "linkedin"
    for local in ("030 12345678", "020-7946-0958", "0161 496 0000"):
        assert check(f"Call {local}") == "phone", local
    # Dates, ranges and figures are not phone numbers.
    for fine in ("01/2020 - 06/2023", "2019 – 2023", "Cut costs 0.5% in Q3", "ISO 9001:2015",
                 "Managed 0 lost-time incidents across 120 sites"):
        assert check(f"Tessa {fine}") is None, fine

    confirmed = {"email": "tessa.okonkwo@example.test", "linkedin": "linkedin.com/in/tessa-ok"}
    check = _document_check(types.SimpleNamespace(discovery_data={"contact": confirmed}))
    assert check("Tessa | linkedin.com/in/tessa-ok") is None
    assert check("Tessa | linkedin.com/in/someone-else") == "linkedin"


def test_word_conversion_never_embeds_local_files_or_raw_xml(tmp_path, monkeypatch):
    # Model-written Markdown must not be able to pull server files into a deliverable.
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-VALUE")
    monkeypatch.setenv("PANDOC_LEAK_CANARY", "CANARY-ENV-VALUE")
    src = _write(tmp_path, "evil.md", (
        f"# Jane Doe\n\n![photo]({secret}) ![env](/proc/self/environ) "
        "![remote](http://127.0.0.1:9/x.png)\n\n"
        "```{=openxml}\n<w:p><w:r><w:t>RAWXML</w:t></w:r></w:p>\n```\n"
    ))
    out = tmp_path / "evil.docx"
    _pandoc_convert(src, out, TEMPLATE)
    from zipfile import ZipFile
    with ZipFile(out) as z:
        assert not [n for n in z.namelist() if n.startswith("word/media/")]
        blob = b"".join(z.read(n) for n in z.namelist())
    assert b"TOP-SECRET-VALUE" not in blob and b"CANARY-ENV-VALUE" not in blob
    assert b"RAWXML" not in blob
    assert "photo" in _docx_text(out)  # images degrade to their alt text
