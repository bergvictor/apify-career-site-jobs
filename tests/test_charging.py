"""ApifyJobSink against a fake that behaves like the SDK's charging manager (the real SDK is covered by
test_ppe_integration.py)."""

from types import SimpleNamespace

from src.charging import JOB_EVENT, PUSH_BATCH_SIZE, ApifyJobSink


class FakeChargingManager:
    def __init__(self, budget: int | None) -> None:
        self.budget = budget  # how many job events the user's max charge allows
        self.charged = 0

    def compute_push_data_limit(self, items_count: int, event_name: str, *, is_default_dataset: bool) -> int:
        assert event_name == JOB_EVENT and is_default_dataset
        if self.budget is None:
            return items_count
        return max(0, min(items_count, self.budget - self.charged))


class FakeActor:
    def __init__(self, budget: int | None) -> None:
        self.manager = FakeChargingManager(budget)
        self.dataset: list[dict] = []
        self.push_calls: list[tuple[int, str | None]] = []

    def get_charging_manager(self) -> FakeChargingManager:
        return self.manager

    async def push_data(self, items: list[dict], *, charged_event_name: str | None = None):
        self.push_calls.append((len(items), charged_event_name))
        allowed = self.manager.compute_push_data_limit(len(items), charged_event_name, is_default_dataset=True)
        self.dataset.extend(items[:allowed])
        self.manager.charged += allowed
        reached = self.manager.budget is not None and self.manager.charged >= self.manager.budget
        return SimpleNamespace(event_charge_limit_reached=reached, charged_count=allowed)


def jobs(n: int, start: int = 0) -> list[dict]:
    return [{"id": f"job-{i}"} for i in range(start, start + n)]


async def test_unlimited_pushes_everything_with_job_event() -> None:
    actor = FakeActor(budget=None)
    sink = ApifyJobSink(actor)
    assert sink.remaining() is None
    assert await sink.push(jobs(3)) == 3
    assert not sink.limit_reached
    assert actor.push_calls == [(3, "job")]


async def test_stops_exactly_at_charge_limit() -> None:
    actor = FakeActor(budget=5)
    sink = ApifyJobSink(actor)
    assert sink.remaining() == 5
    assert await sink.push(jobs(3)) == 3
    assert not sink.limit_reached
    assert await sink.push(jobs(4, start=3)) == 2  # only what fits is pushed (and charged)
    assert sink.limit_reached
    assert sink.remaining() == 0
    assert await sink.push(jobs(2, start=7)) == 0  # nothing more after the limit
    assert [item["id"] for item in actor.dataset] == [f"job-{i}" for i in range(5)]
    assert sink.pushed == 5 and actor.manager.charged == 5


async def test_limit_reached_flag_when_budget_ends_on_batch_boundary() -> None:
    actor = FakeActor(budget=2)
    sink = ApifyJobSink(actor)
    assert await sink.push(jobs(2)) == 2
    assert sink.limit_reached  # the SDK reported the limit; later companies are skipped


async def test_large_pushes_are_batched() -> None:
    actor = FakeActor(budget=None)
    sink = ApifyJobSink(actor)
    assert await sink.push(jobs(PUSH_BATCH_SIZE * 2 + 1)) == PUSH_BATCH_SIZE * 2 + 1
    assert [n for n, _ in actor.push_calls] == [PUSH_BATCH_SIZE, PUSH_BATCH_SIZE, 1]


async def test_zero_budget_pushes_nothing() -> None:
    actor = FakeActor(budget=0)
    sink = ApifyJobSink(actor)
    assert await sink.push(jobs(3)) == 0
    assert sink.limit_reached and actor.dataset == [] and actor.push_calls == []
