"""Command line: ``python -m receipts serve | check | record-fixtures``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from .cache import HttpCache
from .examples import EXAMPLES, get_example
from .http import Fetcher, FixtureTransport, RecordingTransport
from .judges import HeuristicJudge, judge_from_env
from .models import Report
from .pipeline import Auditor
from .server import DEMO_FIXTURE, Settings, create_app, default_cache_path

_MARK = {"supported": "OK  ", "contradicted": "FAIL", "unverifiable": " ?  "}


def _print_report(report: Report) -> None:
    score = "n/a" if report.trust_score is None else f"{report.trust_score}/100"
    print(f"\nTrust score: {score}  ({report.grade})")
    print(report.summary, "\n")
    for r in report.claims:
        print(f"[{_MARK[r.verdict.value]}] {r.claim.text}")
        print(f"        {r.reason}")
        if r.evidence:
            print(f"        source: {r.evidence.source_url}")
    if report.citations:
        print("\nReferences")
        for c in report.citations:
            print(f"  [{c.status.value:>12}] {c.citation.raw[:90]}")
            print(f"                 {c.reason}")
            for m in c.mismatches:
                print(f"                 - {m}")


async def _check(text: str, sources: str, as_json: bool) -> int:
    if sources == "demo":
        fetcher = Fetcher(transport=FixtureTransport.from_file(DEMO_FIXTURE), retries=0)
    else:
        fetcher = Fetcher(cache=HttpCache(default_cache_path()))
    try:
        report = await Auditor(fetcher, judge=judge_from_env(), sources=sources).run(text)
    finally:
        await fetcher.aclose()
    if as_json:
        print(report.model_dump_json(indent=2))
    else:
        _print_report(report)
    return 0


async def _record(path: Path, fresh: bool) -> int:
    seed = {} if fresh or not path.exists() else FixtureTransport.from_file(path).responses
    recorder = RecordingTransport(seed=seed)
    fetcher = Fetcher(transport=recorder, retries=5, backoff=3.0)
    auditor = Auditor(fetcher, judge=HeuristicJudge(), concurrency=1)
    for example in EXAMPLES:
        report = await auditor.run(example["text"])
        print(f"{example['id']}: score {report.trust_score} - {report.summary}")
    await fetcher.aclose()
    recorder.dump(path)
    print(f"wrote {len(recorder.recorded)} responses to {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="receipts", description="Audit AI-written text against real sources.")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8101)
    serve.add_argument("--offline", action="store_true", help="answer every request from the demo fixtures")

    check = sub.add_parser("check", help="audit text from a file, stdin, or a built-in example")
    check.add_argument("file", nargs="?", help="text file (default: stdin)")
    check.add_argument("--example", choices=[e["id"] for e in EXAMPLES])
    check.add_argument("--sources", choices=["live", "demo"], default="live")
    check.add_argument("--json", action="store_true")

    record = sub.add_parser("record-fixtures", help="re-record the offline demo fixtures (needs internet)")
    record.add_argument("--out", type=Path, default=DEMO_FIXTURE)
    record.add_argument("--fresh", action="store_true", help="re-fetch everything instead of filling gaps")

    args = parser.parse_args(argv)
    if args.command == "serve":
        import uvicorn

        app = create_app(Settings(offline=args.offline))
        print(f"Receipts running at http://{args.host}:{args.port}")
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
        return 0
    if args.command == "check":
        if args.example:
            text = (get_example(args.example) or {})["text"]
        elif args.file:
            text = Path(args.file).read_text()
        else:
            text = sys.stdin.read()
        return asyncio.run(_check(text, args.sources, args.json))
    if args.command == "record-fixtures":
        return asyncio.run(_record(args.out, args.fresh))
    return 1


__all__ = ["main"]
