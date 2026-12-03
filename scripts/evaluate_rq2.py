#!/usr/bin/env python3
"""RQ2 evaluation harness: profile similarity, discovery testing, and trace check.

Examples:
    # Everything, on the committed pilot assets
    python scripts/evaluate_rq2.py all \
        --generated examples/rq2-exports/rq2-profile-package-example.json \
        --reference examples/rq2-gold \
        --rq1 examples/rq1-exports/rq1-rules-example.json \
        --corpus examples/requirement-corpus \
        --testbed examples/discovery-testbed \
        --out evaluation/rq2-result.json

    # Track A only. Any two profiles work: RQ2 package, LinkML YAML, or SHACL Turtle.
    python scripts/evaluate_rq2.py similarity --generated a.yaml --reference b.yaml

    # Trace check only (no reference profile needed)
    python scripts/evaluate_rq2.py trace \
        --generated examples/rq2-exports/rq2-profile-package-example.json \
        --rq1 examples/rq1-exports/rq1-rules-example.json \
        --corpus examples/requirement-corpus

    # Propose how a generated profile expresses each testbed fact; review before use
    python scripts/evaluate_rq2.py propose-binding \
        --generated examples/rq2-exports/rq2-profile-package-example.json \
        --testbed examples/discovery-testbed \
        --out examples/discovery-testbed/bindings/generated.yaml

Each run writes one result file (JSON) holding every item, and a Markdown report
beside it. See docs/profile-evaluation.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'profile-evaluation'))

import yaml  # noqa: E402

from profile_evaluation.embedding import create_embedder  # noqa: E402
from profile_evaluation.loaders import delta_over_base, from_linkml, load_profile  # noqa: E402
from profile_evaluation.report import write_report, write_result  # noqa: E402
from profile_evaluation.runner import DEFAULT_BASE, PARTS, EvaluationError, RunConfig, run_evaluation  # noqa: E402
from profile_evaluation.testbed import load_testbed, propose_binding  # noqa: E402

COMMAND_PARTS = {
    'similarity': ['similarity'],
    'discovery': ['discovery', 'behaviour'],
    'trace': ['trace'],
    'all': list(PARTS),
}


def main() -> int:
    parser = argparse.ArgumentParser(description='Evaluate a generated profile against a reference profile.')
    parser.add_argument('command', choices=[*COMMAND_PARTS, 'propose-binding'])
    parser.add_argument('--generated', help='RQ2 package JSON, LinkML YAML, or SHACL Turtle')
    parser.add_argument('--reference', help='Reference profile file, or a gold directory')
    parser.add_argument('--gold', help='Directory with term-equivalences, match-calibration and element-provenance files')
    parser.add_argument('--base', help=f'Base schema to subtract (default: {DEFAULT_BASE.relative_to(ROOT)})')
    parser.add_argument('--rq1', help='RQ1 export JSON (trace check, error attribution, held-out guard)')
    parser.add_argument('--corpus', help='Source corpus directory (trace check)')
    parser.add_argument('--testbed', help='Discovery testbed directory')
    parser.add_argument('--gold-requirements', help='Gold requirements YAML (default: examples/rq1-gold/requirements.yaml)')
    parser.add_argument('--scope', choices=['delta', 'added', 'full'], default='delta',
                        help='delta: added or changed over the base; added: new terms only; full: whole profiles')
    parser.add_argument('--embedder', help='lexical (default) or openai-compatible; see VPE_EVAL_EMBED_* variables')
    parser.add_argument('--threshold', type=float, help='Embedding threshold (default: calibrated, else 0.5)')
    parser.add_argument('--allow-unconfirmed', action='store_true', help='Dry run with unconfirmed generated bindings')
    parser.add_argument('--label', default=None, help='Condition label stored in the manifest')
    parser.add_argument('--out', type=Path, default=None, help='Result JSON path; a .md report is written beside it')
    args = parser.parse_args()

    if args.command == 'propose-binding':
        return propose(args)

    config = RunConfig(
        generated=args.generated,
        reference=args.reference,
        base=args.base,
        gold=args.gold,
        rq1=args.rq1,
        corpus=args.corpus,
        testbed=args.testbed,
        gold_requirements=args.gold_requirements,
        label=args.label or args.command,
        parts=COMMAND_PARTS[args.command],
        scope=args.scope,
        embedder=args.embedder,
        threshold=args.threshold,
        allow_unconfirmed_bindings=args.allow_unconfirmed,
        cache_dir=str(ROOT / 'evaluation' / 'cache'),
    )
    if args.command == 'all':
        # Run what the inputs allow, and say what was left out.
        if not args.testbed:
            config.parts = [part for part in config.parts if part not in {'discovery', 'behaviour'}]
        if not (args.rq1 and args.generated and args.generated.endswith('.json')):
            config.parts = [part for part in config.parts if part != 'trace']
        if not args.reference:
            config.parts = [part for part in config.parts if part not in {'similarity', 'behaviour'}]
        skipped = [part for part in PARTS if part not in config.parts]
        if skipped:
            print(f'Skipping {", ".join(skipped)}: required inputs were not given.', file=sys.stderr)
    try:
        result = run_evaluation(config)
    except EvaluationError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2

    print(json.dumps(result['summary'], indent=2))
    for warning in result['manifest']['warnings']:
        print(f'warning: {warning}', file=sys.stderr)
    if args.out:
        write_result(result, args.out)
        report = write_report(result, args.out.with_suffix('.md'))
        print(f'Wrote {args.out} and {report}')
    return 0


def propose(args: argparse.Namespace) -> int:
    if not (args.generated and args.testbed):
        print('error: propose-binding needs --generated and --testbed', file=sys.stderr)
        return 2
    base_path = Path(args.base) if args.base else DEFAULT_BASE
    base = from_linkml(yaml.safe_load(base_path.read_text(encoding='utf-8')), 'base')
    profile = delta_over_base(load_profile(args.generated, 'generated').primary, base)
    testbed = load_testbed(args.testbed)
    binding = propose_binding(profile, testbed, testbed.bindings.get('dcat-ap-baseline'), create_embedder(args.embedder), name='generated')
    text = yaml.safe_dump(binding, sort_keys=False, allow_unicode=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding='utf-8')
        print(f'Wrote {args.out}. Review every row before running discovery.')
    else:
        print(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
