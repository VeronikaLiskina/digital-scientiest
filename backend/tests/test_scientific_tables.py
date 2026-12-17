"""Table units never travel to a foreign source, column, row or prose."""
import pytest

from app.services.scientific_grounding import ScientificGroundingError, validate_scientific_grounding


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def check(claim, *quotes):
    sources = [{"source_id": str(i), "publication_id": 1, "quote": quote} for i, quote in enumerate(quotes)]
    validate_scientific_grounding([{"text": claim, "source_ids": [s["source_id"] for s in sources]}], sources)


TABLE = "Sample | Age, Ma | Duration, Myr\nAlpha | 417 ± 2 | 9\nBeta | 263 ± 5 | 12"


@pytest.mark.parametrize("claim", [
    "The Alpha age is 417 ± 2 Ma.",
    "The Beta age is 263 ± 5 Ma.",
    "The Alpha duration is 9 Myr.",
])
def test_explicit_header_unit_applies_only_to_its_column_and_row(claim):
    check(claim, TABLE)


def test_tab_delimited_table_and_shared_giga_unit():
    check("The Alpha age is 1400 ± 20 Ma.", "Sample\tAge (Ga)\nAlpha\t1.40 ± 0.02\nBeta\t2.1 ± 0.1")


def test_flattened_single_age_column_retains_header_unit_without_inventing_rows():
    check("Датировки составляют 417 ± 2 и 263 ± 5 млн лет.",
          "Образцы Типы Этап Возраст, млн лет Alpha I 417 ± 2 Beta II 263 ± 5 Полученные данные согласуются.")


@pytest.mark.parametrize("claim", [
    "The Alpha age is 263 ± 5 Ma.",
    "The Alpha age is 9 Ma.",
    "The Alpha duration is 417 Myr.",
    "The Alpha age is 417 ± 20 Ma.",
    "The Alpha age is 417 Ga.",
])
def test_wrong_row_column_uncertainty_or_dimension_is_rejected(claim):
    with pytest.raises(ScientificGroundingError):
        check(claim, TABLE)


@pytest.mark.parametrize("quotes", [
    ("Sample | Age, Ma\nAlpha | —", "Beta 417 ± 2"),
    ("The sample age is discussed in Ma. There are 417 ± 2 grains.",),
    ("Sample Age, Ma Height, m Alpha 417 ± 2 900 ± 3",),
    ("Образцы Возраст, млн лет Alpha 263 ± 5\n\nPressure 417 ± 2 MPa",),
    ("Samples Age Ma Depth m Alpha 263 ± 0.5 417 ± 2",),
    ("Samples Age Ma Pb ratio Alpha 263 ± 0.5 417 ± 2",),
])
def test_header_is_not_a_license_to_borrow_arbitrary_or_foreign_numbers(quotes):
    with pytest.raises(ScientificGroundingError):
        check("The sample age is 417 ± 2 Ma.", *quotes)


def test_markdown_alignment_row_is_not_a_measurement():
    check("The Alpha age is 417 ± 2 Ma.", "| Sample | Age (Ma) |\n| :--- | ---: |\n| Alpha | 417 ± 2 |")


def test_cell_offsets_identify_the_column_not_equal_text_in_the_label():
    from app.services.scientific_tables import table_values
    cells = table_values("Sample | Age, Ma\nAlpha417 | 417")
    assert len(cells) == 1
    assert (cells[0].start, cells[0].end) == (28, 31)


def test_asymmetric_table_error_retains_header_and_each_error_bound():
    quote = "Sample | Age, Ma\nAlpha | 412.8 (+0.3/-1.2)"
    check("The Alpha age is 412.8 +0.3/–1.2 Ma.", quote)
    with pytest.raises(ScientificGroundingError):
        check("The Alpha age is 412.8 +0.3/–1.3 Ma.", quote)
