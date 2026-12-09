from priorauth.ratelimit import RateLimiter
from support import Clock, MigratedDb


async def test_allows_up_to_the_limit_then_blocks() -> None:
    limiter = RateLimiter(MigratedDb(), Clock())
    results = [await limiter.hit("k", 3, 60) for _ in range(5)]
    assert [r.allowed for r in results] == [True, True, True, False, False]
    assert results[3].retry_after >= 1


async def test_callers_and_buckets_are_counted_separately() -> None:
    limiter = RateLimiter(MigratedDb(), Clock())
    for _ in range(3):
        await limiter.hit("create:client:1.1.1.1", 3, 60)
    assert not (await limiter.hit("create:client:1.1.1.1", 3, 60)).allowed
    assert (await limiter.hit("create:client:2.2.2.2", 3, 60)).allowed
    assert (await limiter.hit("other:client:1.1.1.1", 3, 60)).allowed


async def test_a_new_window_starts_fresh_and_old_rows_are_deleted() -> None:
    db, clock = MigratedDb(), Clock()
    limiter = RateLimiter(db, clock)
    for _ in range(4):
        await limiter.hit("k", 3, 60)
    assert not (await limiter.hit("k", 3, 60)).allowed
    clock.t += 61
    assert (await limiter.hit("k", 3, 60)).allowed
    rows = await db.fetch_all("SELECT window FROM rate_limits")
    assert len(rows) == 1  # the expired window was tidied away


async def test_retry_after_counts_down_to_the_window_end() -> None:
    clock = Clock(1_000_000.0 - (1_000_000 % 60) + 50)  # 50 s into a window
    limiter = RateLimiter(MigratedDb(), clock)
    await limiter.hit("k", 1, 60)
    blocked = await limiter.hit("k", 1, 60)
    assert not blocked.allowed and blocked.retry_after == 10
