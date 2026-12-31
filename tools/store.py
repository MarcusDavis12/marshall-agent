"""Shared access to the curated tables. Read once, then kept in memory."""

from functools import cache

from core.records import Record, RecordStore


@cache
def store() -> RecordStore:
    return RecordStore.load()


@cache
def known_ingredients() -> frozenset[str]:
    """Ingredients of every drug in drugs.json. Anything else has not been curated."""
    return frozenset(i for row in store().table("drugs") for i in row.ingredients)


def policy(key: str) -> Record:
    record = store().get(f"policy:{key}")
    if record is None:
        raise KeyError(f"policy:{key} is missing from data/tables/policy.json")
    return record


def clean(name: str) -> str:
    return " ".join(name.lower().split())
