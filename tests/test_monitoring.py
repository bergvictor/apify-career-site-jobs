from datetime import date

from src.models import Target
from src.monitoring import FORGET_AFTER_DAYS, SeenStore, record_key
from tests.support import FakeKV

TARGET = Target("greenhouse", "figma")


async def test_first_run_has_no_seen_jobs_and_stores_delivered_ones() -> None:
    kv = FakeKV()
    store = SeenStore(kv, "daily", date(2026, 10, 11))
    assert await store.load(TARGET) == set()
    await store.save(TARGET, ["1", "2"], listing_ids={"1", "2", "3"})
    assert kv.writes == 1
    record = kv.data[record_key("daily", TARGET)]
    assert record["seen"] == {"1": "2026-10-11", "2": "2026-10-11"}

    later = SeenStore(kv, "daily", date(2026, 10, 12))
    assert await later.load(TARGET) == {"1", "2"}


async def test_no_write_when_nothing_changed() -> None:
    kv = FakeKV()
    store = SeenStore(kv, "daily", date(2026, 10, 11))
    await store.load(TARGET)
    await store.save(TARGET, ["1"], listing_ids={"1"})
    writes = kv.writes
    again = SeenStore(kv, "daily", date(2026, 10, 12))
    await again.load(TARGET)
    await again.save(TARGET, [], listing_ids={"1"})
    assert kv.writes == writes


async def test_jobs_missing_from_board_are_forgotten_after_grace_period() -> None:
    kv = FakeKV()
    day0 = date(2026, 10, 1)
    store = SeenStore(kv, "m", day0)
    await store.load(TARGET)
    await store.save(TARGET, ["old", "live"], listing_ids={"old", "live"})

    # 'old' disappears: first marked missing, kept during the grace period (protects against flaky listings)
    day1 = date(2026, 10, 2)
    s1 = SeenStore(kv, "m", day1)
    await s1.load(TARGET)
    await s1.save(TARGET, [], listing_ids={"live"})
    assert kv.data[record_key("m", TARGET)]["missing"] == {"old": "2026-10-02"}
    assert await SeenStore(kv, "m", day1).load(TARGET) == {"old", "live"}

    # after the grace period it is dropped
    later = date.fromordinal(day1.toordinal() + FORGET_AFTER_DAYS + 1)
    s2 = SeenStore(kv, "m", later)
    await s2.load(TARGET)
    await s2.save(TARGET, [], listing_ids={"live"})
    assert await SeenStore(kv, "m", later).load(TARGET) == {"live"}


async def test_job_that_reappears_is_no_longer_missing() -> None:
    kv = FakeKV()
    s = SeenStore(kv, "m", date(2026, 10, 1))
    await s.load(TARGET)
    await s.save(TARGET, ["a"], listing_ids={"a"})
    s = SeenStore(kv, "m", date(2026, 10, 2))
    await s.load(TARGET)
    await s.save(TARGET, [], listing_ids=set())
    s = SeenStore(kv, "m", date(2026, 10, 3))
    await s.load(TARGET)
    await s.save(TARGET, [], listing_ids={"a"})
    assert kv.data[record_key("m", TARGET)]["missing"] == {}


async def test_incomplete_listing_never_prunes() -> None:
    kv = FakeKV()
    s = SeenStore(kv, "m", date(2026, 10, 1))
    await s.load(TARGET)
    await s.save(TARGET, ["a", "b"], listing_ids={"a", "b"})
    s = SeenStore(kv, "m", date(2026, 12, 1))
    await s.load(TARGET)
    await s.save(TARGET, ["c"], listing_ids=None)  # e.g. stopped paging early
    assert await SeenStore(kv, "m", date(2026, 12, 1)).load(TARGET) == {"a", "b", "c"}


async def test_monitoring_ids_are_independent() -> None:
    kv = FakeKV()
    a = SeenStore(kv, "config-a", date(2026, 10, 1))
    await a.load(TARGET)
    await a.save(TARGET, ["1"], listing_ids={"1"})
    assert await SeenStore(kv, "config-b", date(2026, 10, 1)).load(TARGET) == set()


def test_record_keys_are_valid_apify_keys() -> None:
    key = record_key("default", Target("ashby", "Some Company & Co"))
    assert len(key) <= 256
    assert all(ch.isalnum() or ch in "!-_.'()" for ch in key)
    assert record_key("default", Target("ashby", "Linear")) == record_key("default", Target("ashby", "linear"))
