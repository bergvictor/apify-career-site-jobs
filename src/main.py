"""Apify Actor entry point: read input, run the scraper, store the run summary in OUTPUT."""

from __future__ import annotations

from apify import Actor, Event

from .charging import ApifyJobSink
from .config import InputError, parse_input
from .http_client import HttpClient
from .monitoring import STATE_STORE_NAME
from .runner import Runner


async def main() -> None:
    async with Actor:
        try:
            cfg = parse_input(await Actor.get_input())
        except InputError as exc:
            Actor.log.error(f"Invalid input: {exc}")
            await Actor.set_value("OUTPUT", {"error": str(exc)})
            await Actor.fail(status_message=f"Invalid input: {exc}"[:900])
            return
        for warning in cfg.warnings:
            Actor.log.warning(warning)

        seen_kv = await Actor.open_key_value_store(name=STATE_STORE_NAME) if cfg.only_new_jobs else None
        state_kv = await Actor.open_key_value_store()
        sink = ApifyJobSink(Actor)

        async with HttpClient(max_concurrency=cfg.max_concurrency, per_host_limit=min(3, cfg.max_concurrency)) as http:
            runner = Runner(cfg, http=http, sink=sink, log=Actor.log, seen_kv=seen_kv, state_kv=state_kv)
            Actor.on(Event.PERSIST_STATE, runner.persist_state)
            Actor.on(Event.MIGRATING, runner.persist_state)
            outcome = await runner.run()

        await Actor.set_value("OUTPUT", outcome.summary)
        if outcome.failed:
            Actor.log.error(outcome.status_message)
            await Actor.fail(status_message=outcome.status_message)
        else:
            Actor.log.info(outcome.status_message)
            await Actor.exit(status_message=outcome.status_message)
