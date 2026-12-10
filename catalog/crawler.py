"""Краулер каталога bigfura.ru: sitemap -> карточки -> Repo.upsert_products."""
from __future__ import annotations

import argparse
import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Awaitable, Callable

import httpx

from catalog.parser import is_allowed, parse_product, parse_sitemap
from config import settings

log = logging.getLogger(__name__)

USER_AGENT = "BigfuraBot/1.0 (+catalog sync)"
TIMEOUT_S = 20.0
MAX_RETRIES = 3
BATCH_SIZE = 50
BACKOFF_BASE_S = 1.0


@dataclass
class CrawlResult:
    urls_total: int = 0
    pages_fetched: int = 0
    products_saved: int = 0
    errors: int = 0
    back_in_stock: list[int] = field(default_factory=list)
    duration_s: float = 0.0


class _RateLimiter:
    """Общий лимит: не чаще одного запроса за 1/rps секунд."""

    def __init__(self, rps: float):
        self.interval = 1.0 / rps if rps > 0 else 0.0
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        if not self.interval:
            return
        async with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.interval
        if delay > 0:
            await asyncio.sleep(delay)


async def _get(client: httpx.AsyncClient, limiter: _RateLimiter, url: str) -> httpx.Response | None:
    """GET с ретраями на 5xx/сетевые ошибки. None — не удалось. 404 и т.п. возвращаются как есть."""
    for attempt in range(MAX_RETRIES + 1):
        await limiter.wait()
        try:
            r = await client.get(url, headers={"User-Agent": USER_AGENT})
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPStatusError("server error", request=r.request, response=r)
            return r
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            if attempt == MAX_RETRIES:
                log.warning("fetch failed %s: %r", url, e)
                return None
            await asyncio.sleep(BACKOFF_BASE_S * (2 ** attempt))
    return None


async def _collect_urls(client: httpx.AsyncClient, limiter: _RateLimiter, root: str) -> tuple[list[str], int]:
    """Рекурсивно обходит sitemap-индекс. Возвращает (urls, число ошибок)."""
    urls: list[str] = []
    seen_maps: set[str] = set()
    errors = 0
    queue = [root]
    while queue:
        sm = queue.pop(0)
        if sm in seen_maps or not is_allowed(sm):
            continue
        seen_maps.add(sm)
        r = await _get(client, limiter, sm)
        if r is None or r.status_code != 200:
            errors += 1
            continue
        pages, nested = parse_sitemap(r.text)
        urls.extend(pages)
        queue.extend(nested)
    seen: set[str] = set()
    out = []
    for u in urls:
        if u not in seen and is_allowed(u):
            seen.add(u)
            out.append(u)
    return out, errors


async def crawl(
    repo,
    *,
    limit: int | None = None,
    rps: float = settings.crawl_rps,
    concurrency: int = 3,
    on_progress: Callable[[int, int], Awaitable[None]] | None = None,
    client: httpx.AsyncClient | None = None,
) -> CrawlResult:
    started = time.monotonic()
    res = CrawlResult()
    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_S, follow_redirects=True
        )
    limiter = _RateLimiter(rps)
    try:
        urls, errs = await _collect_urls(client, limiter, settings.site_url.rstrip("/") + "/sitemap.xml")
        res.errors += errs
        if limit is not None:
            urls = urls[:limit]
        res.urls_total = len(urls)

        queue: asyncio.Queue[str] = asyncio.Queue()
        for u in urls:
            queue.put_nowait(u)
        batch: list = []
        done = 0
        flush_lock = asyncio.Lock()

        async def flush(force: bool = False) -> None:
            async with flush_lock:
                if batch and (force or len(batch) >= BATCH_SIZE):
                    chunk = batch[:]
                    batch.clear()
                    res.back_in_stock.extend(await repo.upsert_products(chunk))
                    res.products_saved += len(chunk)

        async def worker() -> None:
            nonlocal done
            while True:
                try:
                    url = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    r = await _get(client, limiter, url)
                    if r is None:
                        res.errors += 1
                    elif r.status_code == 200:
                        res.pages_fetched += 1
                        p = parse_product(r.text, str(r.url) if str(r.url).startswith("http") else url)
                        if p is not None:
                            p.url = url
                            batch.append(p)
                    elif r.status_code != 404:
                        res.errors += 1
                    else:
                        res.pages_fetched += 1
                except Exception:  # noqa: BLE001 - одна плохая страница не должна ронять обход
                    log.exception("parse error %s", url)
                    res.errors += 1
                done += 1
                await flush()
                if on_progress:
                    try:
                        await on_progress(done, res.urls_total)
                    except Exception:  # noqa: BLE001
                        log.exception("on_progress failed")

        await asyncio.gather(*(worker() for _ in range(max(1, concurrency))))
        await flush(force=True)
        await repo.set_meta("last_crawl", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    finally:
        if own_client:
            await client.aclose()
    res.duration_s = round(time.monotonic() - started, 2)
    return res


async def _main(args: argparse.Namespace) -> None:
    from db.repo import Repo

    repo = await Repo(args.db or settings.db_path).connect()
    try:
        async def progress(done: int, total: int) -> None:
            if done % 25 == 0 or done == total:
                print(f"  {done}/{total}", flush=True)

        res = await crawl(repo, limit=args.limit, rps=args.rps, concurrency=args.concurrency, on_progress=progress)
        print(
            f"urls={res.urls_total} fetched={res.pages_fetched} saved={res.products_saved} "
            f"errors={res.errors} back_in_stock={len(res.back_in_stock)} time={res.duration_s}s"
        )
    finally:
        await repo.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Обход каталога bigfura.ru")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--db", default=None)
    ap.add_argument("--rps", type=float, default=settings.crawl_rps)
    ap.add_argument("--concurrency", type=int, default=3)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(_main(ap.parse_args()))


if __name__ == "__main__":
    main()
