"""Natural requests for article lists must not enter scientific answer generation."""
import pytest

from app.api import assistant
from app.services.publication_search_service import parse_publication_search


def fail_model(*args, **kwargs):
    raise AssertionError('Publication-list requests must use the catalog, without models')


@pytest.mark.parametrize('question', [
    'Выдай мне публикации о вулканизме',
    'Дай статьи про вулканизм',
    'Предоставь список публикаций по вулканизму',
    'Мне нужны публикации о вулканизме',
    'Хочу найти статьи о вулканизме',
    'Покажи список публикаций о вулканизме',
    'Какие есть публикации о вулканизме?',
    'Можешь выдать мне публикации о вулканизме?',
    'Вывести публикации о вулканизме',
    'Подборка статей о вулканизме',
    'Выдай публикации по теме «вулканизм»',
    'Покажи статьи о "вулканизме"',
    'Дай статьи про вулканизм из базы',
])
async def test_natural_topic_lists_return_real_catalog_without_models(client, monkeypatch, question):
    titles = ['Вулканизм Сибири', 'Volcanic rocks of Mongolia', 'Ботаника Байкала']
    ids = [(await client.post('/api/publications', json={'title': title})).json()['id'] for title in titles]
    monkeypatch.setattr(assistant, 'get_embedding_service', fail_model)
    monkeypatch.setattr(assistant, 'get_reranker_service', fail_model)
    monkeypatch.setattr(assistant, 'LocalLLMService', fail_model)
    data = await client.post('/assistant/ask', json={'question': question, 'mode': 'publications'})
    assert data.status_code == 200, data.text
    result = data.json()
    assert result['answer_origin'] == 'catalog'
    assert result['catalog']['total'] == 2
    assert {item['publication_id'] for item in result['catalog']['items']} == set(ids[:2])
    assert 'недостаточно' not in result['answer'].casefold()


@pytest.mark.parametrize('question', [
    'Какие причины вулканизма описаны в публикациях?',
    'Дай объяснение причин вулканизма по статьям',
    'Какие выводы о вулканизме сделаны в статьях?',
    'Покажи, как публикации объясняют вулканизм',
])
def test_scientific_content_questions_are_not_catalog_requests(question):
    assert parse_publication_search(question) is None
