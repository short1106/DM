import asyncio

from backend.audio.slots import DownloadJob, DownloadSlots


class Work:
    """A controllable download that notes when it starts, stops and finishes."""

    def __init__(self, name, log, listener=None):
        self.name, self.log = name, log
        self.finish = asyncio.Event()
        self.job = DownloadJob(self._run)
        if listener:
            self.job.listeners.add(listener)
        self.task = None

    async def _run(self):
        self.log.append(f"{self.name} starts")
        try:
            await self.finish.wait()
        except asyncio.CancelledError:
            self.log.append(f"{self.name} stops")
            raise
        self.log.append(f"{self.name} done")
        return self.name

    def start(self, slots):
        self.task = asyncio.create_task(self.job.run(slots))
        return self


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


def scenario(coroutine):
    asyncio.run(asyncio.wait_for(coroutine(), 5))


def test_fourth_download_waits():
    async def run():
        log, slots = [], DownloadSlots(3)
        jobs = [Work(f"play{n}", log, f"user{n}").start(slots) for n in range(4)]
        await settle()
        assert log == ["play0 starts", "play1 starts", "play2 starts"]
        assert slots.active == 3
        jobs[1].finish.set()
        await settle()
        assert log[3:] == ["play1 done", "play3 starts"]
        for job in jobs:
            job.finish.set()
        assert await asyncio.gather(*(j.task for j in jobs)) == [j.name for j in jobs]
        assert slots.active == 0

    scenario(run)


def test_playback_overtakes_waiting_prefetch():
    async def run():
        log, slots = [], DownloadSlots(1)
        first = Work("first", log, "a").start(slots)
        await settle()
        prefetch = Work("prefetch", log).start(slots)
        await settle()
        current = Work("current", log, "b").start(slots)
        await settle()
        for job in (first, current, prefetch):
            job.finish.set()
            await settle()
        started = [entry for entry in log if entry.endswith("starts")]
        assert started == ["first starts", "current starts", "prefetch starts"]

    scenario(run)


def test_playback_evicts_one_running_prefetch_which_resumes_later():
    async def run():
        log, slots = [], DownloadSlots(2)
        one, two = Work("one", log).start(slots), Work("two", log).start(slots)
        await settle()
        current = Work("current", log, "a").start(slots)
        await settle()
        assert sum(entry.endswith("stops") for entry in log) == 1
        assert log[-1] == "current starts" and slots.active == 2
        for job in (current, one, two):
            job.finish.set()
        assert await asyncio.gather(one.task, two.task) == ["one", "two"]

    scenario(run)


def test_playback_never_evicts_playback():
    async def run():
        log, slots = [], DownloadSlots(1)
        first = Work("first", log, "a").start(slots)
        await settle()
        second = Work("second", log, "b").start(slots)
        await settle()
        assert log == ["first starts"]
        first.finish.set()
        second.finish.set()
        await asyncio.gather(first.task, second.task)

    scenario(run)


def test_priority_changes_take_effect_while_waiting():
    async def run():
        log, slots = [], DownloadSlots(1)
        skipped = Work("skipped", log, "a").start(slots)
        await settle()
        current = Work("current", log, "b").start(slots)
        await settle()
        skipped.job.listeners.clear()
        slots.wake()
        await settle()
        assert log == ["skipped starts", "skipped stops", "current starts"]
        skipped.job.listeners.add("a")
        slots.wake()
        prefetch = Work("prefetch", log).start(slots)
        current.finish.set()
        await settle()
        assert log[-1] == "skipped starts"
        skipped.finish.set()
        prefetch.finish.set()
        await asyncio.gather(skipped.task, current.task, prefetch.task)

    scenario(run)


def test_cancelled_job_frees_its_slot():
    async def run():
        log, slots = [], DownloadSlots(1)
        job = Work("job", log, "a").start(slots)
        await settle()
        job.task.cancel()
        await asyncio.wait([job.task])
        after = Work("after", log, "a").start(slots)
        after.finish.set()
        assert await after.task == "after"

    scenario(run)
