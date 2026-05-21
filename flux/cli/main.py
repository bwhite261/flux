"""
Flux CLI entry point.

Commands:
  flux analyze --repo owner/repo
  flux check   --repo owner/repo --threshold 60
  flux tasks   --repo owner/repo --json
"""
from __future__ import annotations

import argparse
import logging
import sys

from flux import __version__
from flux.cli.commands import analyze, check, tasks, config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flux",
        description="⚡ Flux — Developer Intelligence System (MVP2)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  flux analyze --repo pallets/flask\n"
            "  flux check   --repo pallets/flask --threshold 60\n"
            "  flux tasks   --repo pallets/flask --json\n"
            "  flux config\n"
            "  flux config --create\n"
        ),
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Debug logs")
    parser.add_argument("--version", action="version", version=f"flux {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    p_an = sub.add_parser("analyze", help="Run full analysis pipeline")
    analyze.add_arguments(p_an)

    p_ck = sub.add_parser("check", help="CI-friendly health gate (exit 0/1)")
    check.add_arguments(p_ck)

    p_tk = sub.add_parser("tasks", help="Print recommended tasks (text or JSON)")
    tasks.add_arguments(p_tk)

    p_cf = sub.add_parser("config", help="Show current config or create a starter file")
    config.add_arguments(p_cf)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )

    if args.command == "analyze":
        return analyze.run(args)
    if args.command == "check":
        return check.run(args)
    if args.command == "tasks":
        return tasks.run(args)
    if args.command == "config":
        return config.run(args)

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
