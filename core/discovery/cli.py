"""CLI entrypoint for AIVA Discovery Mode dry-run testing and maintenance."""

import argparse
import asyncio
import json
import sys
from typing import List, Optional

from core.agent.llm_gateway import LLMGateway
from core.discovery.config import DiscoveryConfig
from core.discovery.store import DiscoveryStore
from core.discovery.worker import DiscoveryPipeline
from services.database_service import DatabaseService


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="AIVA Discovery Mode CLI")
    p.add_argument("--dry-run", action="store_true", help="Run search, fetch, extract, and safety gates without writing to SQLite")
    p.add_argument("--topic", type=str, required=True, help="Topic to research")
    p.add_argument("--user-id", type=str, default="dry-run-user", help="Optional user_id for read-only dedupe context")
    p.add_argument("--max-pages", type=int, default=3, help="Max pages to fetch (default 3)")
    return p


async def run_cli_async(args: argparse.Namespace) -> int:
    cfg = DiscoveryConfig.from_env()
    db = DatabaseService(db_path=":memory:") if args.dry_run else DatabaseService()
    store = DiscoveryStore(db)
    llm = LLMGateway()
    pipeline = DiscoveryPipeline(store, llm_gateway=llm, config=cfg)

    res = await pipeline.run_once(
        args.user_id,
        topic=args.topic,
        dry_run=bool(args.dry_run),
        trigger="cli_dry_run" if args.dry_run else "cli",
        max_pages_per_run=max(1, min(10, int(args.max_pages))),
    )
    payload = {
        "dry_run": bool(args.dry_run),
        "status": res.get("status"),
        "topic": res.get("topic"),
        "searches": res.get("searches", 0),
        "pages": res.get("pages", 0),
        "llm_calls": res.get("llm_calls", 0),
        "would_save": res.get("would_save", []),
        "rejected": res.get("rejected", []),
        "error": res.get("error", ""),
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.dry_run:
        print("Pass --dry-run to preview discoveries without modifying the database.", file=sys.stderr)
        return 2
    return asyncio.run(run_cli_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
