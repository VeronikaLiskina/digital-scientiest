import pytest
from app.services.publication_search_service import parse_publication_search


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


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
def test_natural_topic_list_is_a_catalog_query(question):
    filters = parse_publication_search(question)
    assert filters is not None
    assert filters.topic.startswith('вулканизм')
    assert 'базы' not in filters.topic
