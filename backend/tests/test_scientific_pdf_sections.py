import pytest

from app.services.pdf_processing import clean_pdf_text, split_page_into_blocks
from app.utils.pdf_text import normalize_pdf_text
from app.services.semantic_chunking import clean_text_for_semantic_chunking


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def test_discussion_and_subsection_numbers_do_not_depend_on_one_article():
    blocks, section = split_page_into_blocks(
        16,
        "4. Discussion\nTwo intervals are present.\n4.2. The Charoitite Complex\nFedorite releases argon.\n5. Conclusions\nThe dates remain uncertain.",
        "1. Introduction",
    )
    assert [b.section_title for b in blocks] == ["4. Discussion", "4.2. The Charoitite Complex", "5. Conclusions"]
    assert section == "5. Conclusions"
    assert blocks[1].page_number == 16


def test_inline_analytical_heading_keeps_its_own_section():
    text = clean_pdf_text("The samples were prepared. 3. Analytical procedures\nA laser beam was used.")
    blocks, _ = split_page_into_blocks(6, text, "2. Sampling")
    assert blocks[-1].section_title == "3. Analytical procedures"
    assert "laser beam" in blocks[-1].text


def test_control_hyphen_in_russian_pdf_is_not_a_letter_or_word_boundary():
    text = normalize_pdf_text("модифика\x12\nциями и лер\x12цолита; KLB\x121; H = 117 ± 25 км")
    assert text == "модификациями и лерцолита; KLB-1; H = 117 ± 25 км"


def test_appendix_reopens_evidence_after_publisher_back_matter():
    blocks, _ = split_page_into_blocks(17, "Funding:\nGrant 123.\nAppendix A\nBiotite 135.76 ± 0.68 Ma.", "5. Conclusions")
    assert len(blocks) == 1
    assert blocks[0].section_title == "Appendix A"
    assert "135.76" in blocks[0].text


def test_cleaning_preserves_repeated_table_values():
    text = clean_pdf_text("Table 2\nUdokan\nTunka\nH, km\n117 ± 25\n102 ± 16\n102 ± 16")
    assert text.count("102 ± 16") == 2


def test_semantic_cleaning_keeps_numeric_rows_with_table_identity():
    text = "Table 2. Depths\nField Udokan Tunka\nH, km 117 ± 25 102 ± 16 95 ± 18\nThe depths decrease."
    cleaned = clean_text_for_semantic_chunking(text)
    assert "Table 2. Depths" in cleaned
    assert "H, km 117 ± 25 102 ± 16 95 ± 18" in cleaned
