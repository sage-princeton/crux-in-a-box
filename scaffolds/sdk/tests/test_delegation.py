"""The shared delegation limiter queues work beyond capacity and releases slots on every exit."""

import asyncio
from contextvars import Context

import pytest

from crux_scaffold.openai_agents_sdk.delegation_limiter import DelegationLimiter


@pytest.mark.parametrize("concurrent", [1, 2, 3])
# docstr-coverage:excused `TODO(AE-397): document test_parents_reacquire_capacity_before_resuming.`
def test_parents_reacquire_capacity_before_resuming(concurrent):  # type: ignore[no-untyped-def]  # TODO(AE-398)
    limiter = DelegationLimiter(concurrent)

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        active = peak = 0

        # docstr-coverage:excused `TODO(AE-397): document step.`
        async def step():  # type: ignore[no-untyped-def]  # TODO(AE-398)
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1

        # docstr-coverage:excused `TODO(AE-397): document branch.`
        async def branch(depth):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            async with limiter.slot():
                await step()
                if depth:
                    await asyncio.gather(*(branch(depth - 1) for _ in range(3)))
                await step()

        await asyncio.gather(*(branch(2) for _ in range(3)))
        assert peak == concurrent
        assert active == 0

    asyncio.run(asyncio.wait_for(exercise(), 2))


# docstr-coverage:excused `TODO(AE-397): document test_cancelling_a_queued_delegate_does_not_steal_capacity.`
def test_cancelling_a_queued_delegate_does_not_steal_capacity():  # type: ignore[no-untyped-def]  # TODO(AE-398)
    limiter = DelegationLimiter(1)

    # docstr-coverage:excused `TODO(AE-397): document exercise.`
    async def exercise():  # type: ignore[no-untyped-def]  # TODO(AE-398)
        entered = []

        # docstr-coverage:excused `TODO(AE-397): document queued.`
        async def queued(name):  # type: ignore[no-untyped-def]  # TODO(AE-398)
            async with limiter.slot():
                entered.append(name)

        async with limiter.slot():
            cancelled = asyncio.create_task(queued("cancelled"), context=Context())
            remaining = asyncio.create_task(queued("remaining"), context=Context())
            await asyncio.sleep(0)
            cancelled.cancel()
            with pytest.raises(asyncio.CancelledError):
                await cancelled
            assert entered == []
        await remaining
        assert entered == ["remaining"]
        await queued("after")

    asyncio.run(asyncio.wait_for(exercise(), 2))
