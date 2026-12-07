from unittest.mock import patch

import pytest

from app.core.config import settings
from app.services import pdf_import as metadata
from app.schemas.ai_publication_analysis import AIPublicationAnalysisResponse
from app.services.publication_metadata_models import ExtractedPublicationMetadata


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


@pytest.mark.parametrize('heading', ['References', 'References and Notes', 'Bibliography', 'Literature cited', 'Список литературы', 'Литература'])
def test_reference_doi_is_not_assigned_to_the_article(heading):
    assert metadata._extract_doi('A geological study\nAbstract\nFindings.\n' + heading + '\nSmith 2025. DOI: 10.1234/other-paper') is None


def test_ambiguous_header_dois_are_not_guessed():
    assert metadata._extract_doi('DOI: 10.1234/one\nDOI: 10.1234/two\nAbstract\nText') is None


def test_valid_doi_is_case_normalized_and_preserves_balanced_parentheses():
    assert metadata._extract_doi('DOI: https://doi.org/10.1234/ABC(2024).\nAbstract') == '10.1234/abc(2024)'


def test_doi_wrapped_in_publisher_citation_is_reconstructed():
    assert metadata._extract_doi('Citation: Geological study.\nhttps://doi.org/10.3390/\nmin14111158\nAbstract\nText') == '10.3390/min14111158'


def test_journal_footer_doi_after_abstract_is_preserved():
    assert metadata._extract_doi('Scientific title\nAbstract\nFindings.\nMinerals 2018, 8, 602; doi:10.3390/min8120602') == '10.3390/min8120602'


def test_journal_footer_with_publisher_url_is_preserved():
    text = 'Scientific title\nAbstract\nFindings.\nMinerals 2018, 8, 602; doi:10.3390/min8120602 www.mdpi.com/journal/minerals'
    assert metadata._extract_doi(text) == '10.3390/min8120602'


def test_copyright_footer_keeps_publication_metadata():
    text = 'Title\nAbstract\nFindings.\nCopyright 2024. DOI: 10.1234/current-paper'
    assert metadata._extract_doi(text) == '10.1234/current-paper'
    assert metadata._extract_year(text) == 2024


def test_body_citation_cannot_supply_a_publication_year():
    assert metadata._extract_year('Scientific title\nJohn Smith\nAbstract\nWe discuss data from 2025 (Smith, 2025).') is None


@pytest.mark.parametrize('citation', [
    'See Smith 2025, 14, doi:10.1234/cited-paper for discussion.',
    'See Smith 2025, 14, 32; doi:10.1234/cited-paper for discussion.',
])
def test_body_citation_is_not_a_publisher_footer(citation):
    text = 'Title\nAbstract\n' + citation
    assert metadata._extract_doi(text) is None
    assert metadata._extract_year(text) is None


def test_publication_year_wins_over_received_accepted_and_cited_years():
    text = 'Minerals 2024, 14, 1158\nReceived: 2022\nAccepted: 2023\nAbstract\nSee Jones, 2025.\nReferences\nNew book, 2026.'
    assert metadata._extract_year(text) == 2024


def test_conflicting_publication_years_are_left_for_review():
    assert metadata._extract_year('Published online: 2023\nJournal 2024, Vol. 12\nAbstract\nText') is None


def test_doi_digits_are_not_a_second_publication_year():
    assert metadata._extract_year('Journal 2024, Vol. 10, DOI: 10.1234/2020.123\nAbstract\nText') == 2024


def test_reference_doi_at_document_start_is_not_a_header():
    assert metadata._extract_doi('References\nDOI: 10.1234/other-paper') is None


def merge(analysis, text, **overrides):
    initial = dict(title='Geological observations of basaltic rocks', year=None, language='en',
                   publication_type='article', doi=None, authors=[], keywords=[], topics=[], title_confidence='high')
    initial.update(overrides)
    with patch.object(metadata, 'analyze_publication_text', return_value=analysis):
        return metadata._merge_ai_publication_analysis(ExtractedPublicationMetadata(**initial), full_text=text, filename_title=None)


def test_high_confidence_cannot_supply_invented_year_doi_or_author(monkeypatch):
    monkeypatch.setattr(settings, 'ai_publication_analysis_mode', 'always')
    result = merge(AIPublicationAnalysisResponse(year=2025, doi='10.1234/invented', authors=['James Brown'],
                   field_metadata={key:{'confidence':1.0} for key in ['year','doi','authors']}),
                   'Geological observations of basaltic rocks\nJohn Smith\nAbstract\nScientific results.')
    assert result.year is None and result.doi is None and result.authors == []
    assert len(result.metadata_warnings) >= 3


def test_ai_reference_author_is_not_added_and_native_order_is_kept(monkeypatch):
    monkeypatch.setattr(settings, 'ai_publication_analysis_mode', 'always')
    text = 'Geological observations of basaltic rocks\nJohn Smith; Jane Brown\n2024\nAbstract\nText\nReferences\nJames Green, 2025.'
    result = merge(AIPublicationAnalysisResponse(authors=['James Green', 'Jane Brown', 'John Smith']), text,
                   authors=['John Smith','Jane Brown'])
    assert result.authors == ['John Smith', 'Jane Brown']
    assert result.metadata_warnings


def test_supported_ai_candidates_can_fill_empty_fields(monkeypatch):
    monkeypatch.setattr(settings, 'ai_publication_analysis_mode', 'always')
    text = 'Geological observations of basaltic rocks\nJ. Smith; J. Brown\nPublished: 2024\nDOI: 10.1234/VALID\nAbstract\nText'
    result = merge(AIPublicationAnalysisResponse(year=2024, doi='https://doi.org/10.1234/valid', authors=['J. Smith', 'J. Brown']), text)
    assert result.year == 2024 and result.doi == '10.1234/valid'
    assert result.authors and result.authors_source == 'ai_checked'


def test_ai_missing_doi_is_not_an_error(monkeypatch):
    monkeypatch.setattr(settings, 'ai_publication_analysis_mode', 'always')
    result = merge(AIPublicationAnalysisResponse(), 'Published: 1975\nAbstract\nText')
    assert result.doi is None
    assert not any('DOI' in warning for warning in result.metadata_warnings)


def test_ai_confirmation_preserves_ocr_author_verification(monkeypatch):
    monkeypatch.setattr(settings, 'ai_publication_analysis_mode', 'always')
    text = 'Geological observations of basaltic rocks\nJ. Smith; J. Brown\nPublished: 2024\nAbstract\nText'
    result = merge(AIPublicationAnalysisResponse(authors=['J. Smith', 'J. Brown']), text,
                   title_source='native', authors_source='ocr')
    assert result.authors
    assert result.authors_source == 'ocr'


def test_rejected_ai_title_is_explained(monkeypatch):
    monkeypatch.setattr(settings, 'ai_publication_analysis_mode', 'always')
    result = merge(AIPublicationAnalysisResponse(title='Completely invented title of a study'),
                   'Scientific observations.\nReferences\nCompletely invented title of a study',
                   title=None, title_confidence='low')
    assert result.title is None
    assert any('Название' in warning for warning in result.metadata_warnings)
