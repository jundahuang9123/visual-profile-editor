"""Orchestrates a full evaluation run. Shared by the CLI and the backend routes."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import HARNESS_VERSION, RESULT_SCHEMA_VERSION
from .behaviour import run_behaviour
from .discovery import run_discovery
from .embedding import create_embedder
from .loaders import LoadedProfile, delta_over_base, from_linkml, load_profile, self_consistency, statements_to_shacl
from .model import CanonicalProfile
from .similarity import attribute_misses, calibrate_threshold, compare_profiles
from .testbed import check_held_out, load_testbed, propose_binding
from .trace import run_trace_check

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BASE = REPO_ROOT / 'schemas' / 'dcat_ap_base.yaml'
PARTS = ('similarity', 'discovery', 'behaviour', 'trace')


class EvaluationError(ValueError):
    """Raised when inputs are missing or would make the run unsound."""


@dataclass
class RunConfig:
    generated: str | None = None
    reference: str | None = None
    base: str | None = None
    gold: str | None = None
    rq1: str | None = None
    corpus: str | None = None
    testbed: str | None = None
    gold_requirements: str | None = None
    label: str = 'run'
    parts: list[str] = field(default_factory=lambda: list(PARTS))
    scope: str = 'delta'  # delta | added | full
    embedder: str | None = None
    threshold: float | None = None
    subproperty_credit: float = 0.5
    allow_unconfirmed_bindings: bool = False
    cache_dir: str | None = None


def sha256_file(path: str | Path | None) -> str | None:
    if not path or not Path(path).is_file():
        return None
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding='utf-8')) if path.is_file() else None


def load_reference(path: str | Path) -> tuple[LoadedProfile, Path | None]:
    """Load a reference profile. A gold directory may point elsewhere with ``reference.yaml``."""
    path = Path(path)
    if path.is_dir():
        pointer = _yaml(path / 'reference.yaml') or {}
        if pointer.get('profile'):
            target = (path / pointer['profile']).resolve()
            loaded = load_profile(target, 'reference')
            if pointer.get('shapes'):
                shapes_path = (path / pointer['shapes']).resolve()
                loaded.shacl_text = shapes_path.read_text(encoding='utf-8')
            loaded.notes.append(str(pointer.get('note', '')))
            return loaded, path
        return load_profile(path, 'reference'), path
    return load_profile(path, 'reference'), None


def _scoped(profile: CanonicalProfile, base: CanonicalProfile | None, scope: str) -> CanonicalProfile:
    """``delta``: added or changed over the base. ``added``: new terms only. ``full``: everything."""
    if scope == 'full' or base is None:
        return profile
    delta = delta_over_base(profile, base)
    if scope == 'added':
        delta.statements = [statement for statement in delta.statements if statement.delta_kind == 'added']
    return delta


def run_evaluation(config: RunConfig) -> dict[str, Any]:
    parts = [part for part in config.parts if part in PARTS]
    base_path = Path(config.base) if config.base else DEFAULT_BASE
    base = from_linkml(_yaml(base_path), 'base', str(base_path)) if base_path.is_file() else None
    embedder = create_embedder(config.embedder, config.cache_dir)
    result: dict[str, Any] = {'schema_version': RESULT_SCHEMA_VERSION, 'manifest': {}, 'summary': {}}
    warnings: list[str] = []

    generated = load_profile(config.generated, 'generated') if config.generated else None
    reference, gold_dir = load_reference(config.reference) if config.reference else (None, None)
    if config.gold:
        gold_dir = Path(config.gold)
    rq1_export = json.loads(Path(config.rq1).read_text(encoding='utf-8')) if config.rq1 else None
    package = generated.package if generated else None

    profiles: dict[str, Any] = {}
    scoped: dict[str, CanonicalProfile] = {}
    for role, loaded in (('generated', generated), ('reference', reference)):
        if loaded is None:
            continue
        full = loaded.primary
        full_dump = full.to_dict()
        scoped[role] = _scoped(full, base, config.scope)
        profiles[role] = {
            'path': loaded.path,
            'forms': [form for form, present in (('linkml', loaded.linkml), ('shacl', loaded.shacl)) if present],
            'full': full_dump,
            'compared': scoped[role].to_dict(),
            'self_consistency': self_consistency(loaded.linkml, loaded.shacl) if loaded.linkml and loaded.shacl else None,
        }
    if profiles:
        result['profiles'] = profiles

    # --- Track A ------------------------------------------------------------------
    alignment: dict[str, Any] | None = None
    if 'similarity' in parts:
        if not (generated and reference):
            raise EvaluationError('similarity needs both a generated and a reference profile.')
        equivalences = (_yaml(gold_dir / 'term-equivalences.yaml') or {}).get('equivalences', []) if gold_dir else []
        calibration = None
        threshold = config.threshold
        calibration_pairs = (_yaml(gold_dir / 'match-calibration.yaml') or {}).get('pairs', []) if gold_dir else []
        if calibration_pairs:
            calibration = calibrate_threshold(calibration_pairs, embedder)
            if threshold is None:
                threshold = calibration['threshold']
        if threshold is None:
            threshold = 0.5
            warnings.append('No calibration pairs were found; the embedding threshold defaults to 0.5.')
        alignment = compare_profiles(scoped['generated'], scoped['reference'], embedder, equivalences, threshold, config.subproperty_credit)
        alignment['scope'] = config.scope
        alignment['calibration'] = calibration
        element_provenance = (_yaml(gold_dir / 'element-provenance.yaml') or {}).get('elements', []) if gold_dir else []
        gold_requirements_path = Path(config.gold_requirements) if config.gold_requirements else REPO_ROOT / 'examples' / 'rq1-gold' / 'requirements.yaml'
        gold_requirements = (_yaml(gold_requirements_path) or {}).get('requirements', [])
        if element_provenance:
            alignment['attribution'] = attribute_misses(alignment['unmatched_reference'], element_provenance, gold_requirements, rq1_export, package)
        else:
            alignment['attribution'] = []
            warnings.append('No element-provenance.yaml was found; missed reference elements are not attributed to a pipeline stage.')
        result['similarity'] = alignment

    # --- Track B and the behaviour bridge ----------------------------------------------
    if 'discovery' in parts or 'behaviour' in parts:
        if not config.testbed:
            raise EvaluationError('discovery and behaviour need a testbed directory.')
        testbed = load_testbed(config.testbed)
        leaked = check_held_out(testbed, rq1_export)
        if leaked:
            raise EvaluationError(f'Held-out questions were used as extraction input: {", ".join(leaked)}')
        roles = {'baseline': 'dcat-ap-baseline', 'reference': 'reference', 'generated': 'generated'}
        if 'generated' not in testbed.bindings and generated is not None:
            if not config.allow_unconfirmed_bindings:
                raise EvaluationError(
                    'The testbed has no bindings/generated.yaml. Run `propose-binding`, confirm each row, '
                    'then run again (or pass --allow-unconfirmed for a dry run).'
                )
            testbed.bindings['generated'] = propose_binding(scoped['generated'], testbed, testbed.bindings.get('dcat-ap-baseline'), embedder, name='generated')
        unconfirmed = [
            key for key, row in (testbed.bindings.get('generated', {}).get('keys') or {}).items() if row and row.get('confirmed') is False
        ]
        if unconfirmed and not config.allow_unconfirmed_bindings:
            raise EvaluationError(f'Generated binding has unconfirmed rows: {", ".join(unconfirmed)}. Confirm them or pass --allow-unconfirmed.')
        if unconfirmed:
            warnings.append(f'Discovery ran with unconfirmed binding rows: {", ".join(unconfirmed)}. Results are a dry run.')
        shapes = {
            'baseline': statements_to_shacl(base) if base else None,
            'generated': generated.shapes_graph() if generated else None,
            'reference': reference.shapes_graph() if reference else None,
        }
        sizes = {role: len(profile.statements) for role, profile in scoped.items()}
        sizes['baseline'] = 0
        if 'discovery' in parts:
            result['discovery'] = run_discovery(testbed, roles, shapes, sizes)
        if 'behaviour' in parts and generated and reference and {'generated', 'reference'} <= testbed.bindings.keys():
            result['behaviour'] = run_behaviour(testbed, testbed.bindings['generated'], testbed.bindings['reference'], shapes['generated'], shapes['reference'])

    # --- Trace check ------------------------------------------------------------------
    if 'trace' in parts:
        if not (package and rq1_export):
            raise EvaluationError('trace needs an RQ2 package (--generated) and an RQ1 export (--rq1).')
        result['trace'] = run_trace_check(rq1_export, package, config.corpus, sha256_file(config.rq1), REPO_ROOT / 'requirement-reuse-service')

    result['summary'] = summarise(result)
    result['manifest'] = {
        'harness_version': HARNESS_VERSION,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'label': config.label,
        'parts': [part for part in parts if part in result],
        'embedder': embedder.name,
        'config': asdict(config),
        'inputs': {
            name: {'path': path, 'sha256': sha256_file(path)}
            for name, path in (('generated', config.generated), ('reference', config.reference), ('base', str(base_path)), ('rq1', config.rq1))
            if path
        },
        'warnings': warnings,
    }
    return result


def summarise(result: dict[str, Any]) -> dict[str, Any]:
    """Headline figures for each part."""
    summary: dict[str, Any] = {}
    if 'similarity' in result:
        metrics = result['similarity']['metrics']
        summary['similarity'] = {
            'exact_f1': metrics['exact_term']['f1'],
            'soft_f1': metrics['soft_term']['f1'],
            'placement_same_class': metrics['placement']['same_class'],
            'obligation_agreement': metrics['obligation']['agreement'],
            'generated_size': metrics['profile_size']['generated'],
            'reference_size': metrics['profile_size']['reference'],
        }
    if 'discovery' in result:
        summary['discovery'] = {
            regime: {
                split: result['discovery']['comparison'][regime][split]
                for split in ('all', 'development', 'held_out')
            }
            for regime in result['discovery']['comparison']
        }
    if result.get('behaviour', {}).get('status') == 'checked':
        summary['behaviour'] = {
            'violation_agreement': result['behaviour']['violation_level']['agreement'],
            'warning_agreement': result['behaviour']['warning_level']['agreement'],
            'record_count': result['behaviour']['record_count'],
        }
    if 'trace' in result:
        metrics = result['trace']['metrics']
        summary['trace'] = {
            'backward_completeness': metrics['backward_completeness'],
            'forward_completeness': metrics['forward_completeness'],
            'decision_coverage': metrics['decision_coverage'],
            'checks_passed': metrics['checks_passed'],
            'checks_failed': metrics['checks_failed'],
            'failed_checks': [check['id'] for check in result['trace']['checks'] if check['status'] == 'fail'],
        }
    return summary
