"""Small per-process login failure limiter; deploy with a shared limiter for multiple workers."""
from collections import OrderedDict
from time import monotonic

_WINDOW = 900
_LIMIT = 5
_MAX_KEYS = 10000
_failures: OrderedDict[tuple[str, str], list[float]] = OrderedDict()


def _keys(username: str, address: str):
    return (('account', username.casefold()), ('address', address))


def check_login(username: str, address: str) -> bool:
    now = monotonic()
    for key in _keys(username, address):
        recent = [t for t in _failures.get(key, []) if now - t < _WINDOW]
        if recent:
            _failures[key] = recent
        else:
            _failures.pop(key, None)
        if len(recent) >= _LIMIT:
            return False
    return True


def record_failure(username: str, address: str) -> None:
    now = monotonic()
    for key in _keys(username, address):
        recent = [t for t in _failures.get(key, []) if now - t < _WINDOW]
        _failures[key] = recent + [now]
        _failures.move_to_end(key)
    while len(_failures) > _MAX_KEYS:
        _failures.popitem(last=False)


def clear_failures(username: str, address: str) -> None:
    for key in _keys(username, address):
        _failures.pop(key, None)
