import argparse
import logging
import secrets
import subprocess
import sys

from . import config


def _token() -> str:
    """One token per installation, so that an open dashboard survives a restart."""
    path = config.DATA / "approver.token"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(24), "utf-8")
    return path.read_text("utf-8").strip()


def setup(_args: argparse.Namespace) -> int:
    command = ["docker", "build", "-t", "patchproof-sandbox:latest", "--build-context", f"shop={config.SHOP}"]
    return subprocess.run([*command, str(config.ROOT / "sandbox")]).returncode


def serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .api import create_app
    from .llm import ApiModel
    from .store import Store

    token = _token()
    app = create_app(Store(config.DATA / "patchproof.sqlite"), ApiModel(), token)
    print(f"\n  Dashboard  http://127.0.0.1:{args.port}/#token={token}\n", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", timeout_graceful_shutdown=3)
    return 0


def evaluate(args: argparse.Namespace) -> int:
    from . import benchfiles
    from . import evaluate as evaluation
    from .llm import ApiModel

    parts = set(args.parts.split(","))
    bugs = [b for b in benchfiles.bug_ids() if args.split in ("all", benchfiles.bug(b)["split"])]
    if args.bugs:
        bugs = [b for b in bugs if any(b.startswith(prefix) for prefix in args.bugs)]
    needs_model = parts & {"setups", "attacks"}
    if needs_model and not config.API_KEY:
        print("No API key. Set PATCHPROOF_API_KEY in .env, or measure only the gate with --parts gate.", file=sys.stderr)
        return 2
    print(f"Written to {evaluation.main(bugs, ApiModel() if needs_model else None, parts)}")
    return 0


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="patchproof")
    commands = parser.add_subparsers(required=True)
    commands.add_parser("setup", help="build the sandbox image").set_defaults(run=setup)
    serving = commands.add_parser("serve", help="run the API and the dashboard")
    serving.add_argument("--port", type=int, default=8400)
    serving.set_defaults(run=serve)
    measuring = commands.add_parser("evaluate", help="run the benchmark and write results/")
    measuring.add_argument("bugs", nargs="*", help="bug ids or the start of them; all when empty")
    measuring.add_argument("--split", choices=["dev", "heldout", "all"], default="all")
    measuring.add_argument("--parts", default="gate,setups,attacks", help="any of gate,setups,attacks")
    measuring.set_defaults(run=evaluate)
    args = parser.parse_args()
    sys.exit(args.run(args))
