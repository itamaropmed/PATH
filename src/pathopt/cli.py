from __future__ import annotations

import argparse
import json

from .config import load_config, load_document, load_problem
from .engine import solve
from .models import PluginSpec, SolveConfig
from .persistence import atomic_json
from .templates import BUILDERS, build, catalog, template_info


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pathopt")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("solve")
    run.add_argument("input")
    run.add_argument("--template", choices=sorted(BUILDERS))
    run.add_argument("--config")
    run.add_argument("--seconds", type=float, default=5)
    run.add_argument("--alpha", type=int, default=1000)
    run.add_argument("--output")
    run.add_argument("--resume")
    run.add_argument("--replan", action="store_true")
    service = sub.add_parser("serve", help="run the HTTP/JSON optimization job service")
    service.add_argument("--host", default="127.0.0.1")
    service.add_argument("--port", type=int, default=8765)
    service.add_argument("--max-workers", type=int)
    service.add_argument("--max-seconds", type=float, default=3600.0)
    service.add_argument("--job-store", help="optional local SQLite job/result journal")
    templates = sub.add_parser("templates")
    templates.add_argument("id", nargs="?")
    templates.add_argument("--implemented", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "serve":
        from .service import serve

        server, manager = serve(
            args.host, args.port, args.max_workers, args.max_seconds, job_store=args.job_store
        )
        print(
            json.dumps(
                {
                    "listening": f"http://{args.host}:{server.server_port}/v1",
                    "max_workers": manager.max_workers,
                }
            )
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            manager.close()
        return 0
    if args.command == "templates":
        if args.id:
            result = template_info(args.id)
        elif args.implemented:
            result = sorted(BUILDERS)
        else:
            result = catalog()
        print(json.dumps(result, indent=2))
        return 0
    problem = build(args.template, load_document(args.input)) if args.template else load_problem(args.input)
    if args.config:
        config = load_config(args.config)
    elif problem.adapter == "blackbox":
        config = SolveConfig(
            time_limit_s=args.seconds,
            alpha=args.alpha,
            generators=(PluginSpec(name="ga"), PluginSpec(name="sa")),
            selector=PluginSpec(name="enumerate"),
        )
    else:
        config = SolveConfig(time_limit_s=args.seconds, alpha=args.alpha)
    result = solve(problem, config, resume_from=args.resume, replan=args.replan)
    if args.output:
        atomic_json(args.output, result.model_dump(mode="json"))
    else:
        print(result.model_dump_json(indent=2))
    return 0 if result.selected else 2


if __name__ == "__main__":
    raise SystemExit(main())
