import argparse
import json
import sys

from . import assess as assess_mod
from . import metrics, promote


def cmd_assess(args):
    findings = assess_mod.assess(args.path)
    if args.json:
        print(json.dumps({"score": assess_mod.score(findings), "findings": findings}, indent=2))
    else:
        for f in findings:
            print(f"{f['severity']:<6} {f['rule']}  {f['file']}:{f['line']}  {f['message']}")
            print(f"       fix: {f['fix']}")
        print(f"score {assess_mod.score(findings)}/100, {len(findings)} findings")
    bad = {"high"} if not args.strict else {"high", "medium", "low"}
    return 1 if any(f["severity"] in bad for f in findings) else 0


def cmd_metrics(args):
    if args.sample:
        with open(args.builds, "w", encoding="utf-8") as f:
            json.dump({"builds": metrics.sample()}, f)
        print(f"wrote {args.builds} (synthetic)")
        return 0
    m = metrics.compute(metrics.load(args.builds))
    if args.prometheus:
        print(metrics.to_prometheus(m, args.pipeline), end="")
    elif args.json:
        print(json.dumps(m, indent=2))
    else:
        for k, v in m.items():
            print(f"{k:<28} {v}")
    return 0


def cmd_promote(args):
    with open(args.kustomization, encoding="utf-8") as f:
        text = f.read()
    try:
        new = promote.bump(text, args.image, args.tag)
    except KeyError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    with open(args.kustomization, "w", encoding="utf-8") as f:
        f.write(new)
    print(f"{args.image} -> {args.tag} in {args.kustomization}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="pipelinectl", description="Assess CI/CD definitions, compute delivery metrics, promote images")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("assess", help="scan Jenkinsfiles, GitHub Actions, GitLab CI, Azure Pipelines and Cloud Build files")
    s.add_argument("path")
    s.add_argument("--json", action="store_true")
    s.add_argument("--strict", action="store_true", help="fail on any finding, not only high")
    s.set_defaults(fn=cmd_assess)
    s = sub.add_parser("metrics", help="success rate, duration percentiles and recovery time from a build history")
    s.add_argument("builds", help="JSON from Jenkins api/json, or the file to write with --sample")
    s.add_argument("--sample", action="store_true")
    s.add_argument("--json", action="store_true")
    s.add_argument("--prometheus", action="store_true", help="print Prometheus text format (textfile collector or Pushgateway)")
    s.add_argument("--pipeline", default="default", help="value of the pipeline label with --prometheus")
    s.set_defaults(fn=cmd_metrics)
    s = sub.add_parser("promote", help="set the image tag in a kustomize overlay")
    s.add_argument("kustomization")
    s.add_argument("image")
    s.add_argument("tag")
    s.set_defaults(fn=cmd_promote)
    args = p.parse_args(argv)
    return args.fn(args)
