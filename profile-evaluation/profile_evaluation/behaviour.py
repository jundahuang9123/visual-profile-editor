"""Bridge check: do two shape graphs accept and reject the same records?

Mutants are made at fact level, before any profile is involved: a fact is
removed, or its value kind is flipped. Each record is then expressed under
each profile's own binding and validated with that profile's own shapes. Only
fact keys that both profiles can express are mutated.
"""
from __future__ import annotations

from typing import Any

from rdflib import Graph, URIRef

from .projection import bound, project_sheet
from .testbed import Testbed

SH_NS = 'http://www.w3.org/ns/shacl#'


def _verdict(record: Graph, shapes: Graph) -> dict[str, Any]:
    from pyshacl import validate

    _, report, _ = validate(record, shacl_graph=shapes, inference='none', advanced=False)
    fired = []
    for result in report.subjects(URIRef(SH_NS + 'resultSeverity'), None):
        fired.append({
            'severity': str(report.value(result, URIRef(SH_NS + 'resultSeverity'))).rsplit('#', 1)[-1],
            'path': str(report.value(result, URIRef(SH_NS + 'resultPath')) or ''),
            'component': str(report.value(result, URIRef(SH_NS + 'sourceConstraintComponent')) or '').rsplit('#', 1)[-1],
        })
    return {
        'violation': any(item['severity'] == 'Violation' for item in fired),
        'warning': any(item['severity'] in {'Violation', 'Warning'} for item in fired),
        'fired': sorted(fired, key=lambda item: (item['severity'], item['path'])),
    }


def cohen_kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    if not pairs:
        return None
    total = len(pairs)
    observed = sum(1 for left, right in pairs if left == right) / total
    left_yes = sum(1 for left, _ in pairs if left) / total
    right_yes = sum(1 for _, right in pairs if right) / total
    expected = left_yes * right_yes + (1 - left_yes) * (1 - right_yes)
    if expected == 1.0:
        return 1.0 if observed == 1.0 else None
    return round((observed - expected) / (1 - expected), 4)


def run_behaviour(
    testbed: Testbed,
    generated_binding: dict[str, Any],
    reference_binding: dict[str, Any],
    generated_shapes: Graph,
    reference_shapes: Graph,
) -> dict[str, Any]:
    try:
        import pyshacl  # noqa: F401
    except ImportError:
        return {'status': 'skipped', 'reason': 'pyshacl is not installed'}

    shared_keys = sorted(
        key for key in testbed.fact_keys() if bound(generated_binding, key) and bound(reference_binding, key)
    )
    records = []
    for sheet in testbed.fact_sheets:
        present = {fact['key'] for fact in sheet.get('facts', [])}
        variants: list[tuple[str, dict[str, Any]]] = [('original', {})]
        for key in shared_keys:
            if key in present:
                variants.append((f'drop:{key}', {'drop_key': key}))
                variants.append((f'wrong_kind:{key}', {'wrong_kind_key': key}))
        for label, options in variants:
            generated = _verdict(project_sheet(sheet, generated_binding, 'strict', **options), generated_shapes)
            reference = _verdict(project_sheet(sheet, reference_binding, 'strict', **options), reference_shapes)
            records.append({
                'dataset': sheet['id'],
                'variant': label,
                'generated': generated,
                'reference': reference,
                'agree_violation': generated['violation'] == reference['violation'],
                'agree_warning': generated['warning'] == reference['warning'],
            })

    def level(name: str) -> dict[str, Any]:
        pairs = [(record['generated'][name], record['reference'][name]) for record in records]
        return {
            'agreement': round(sum(1 for left, right in pairs if left == right) / len(pairs), 4) if pairs else None,
            'cohen_kappa': cohen_kappa(pairs),
            'generated_rejects': sum(1 for left, _ in pairs if left),
            'reference_rejects': sum(1 for _, right in pairs if right),
        }

    return {
        'status': 'checked',
        'shared_keys': shared_keys,
        'record_count': len(records),
        'violation_level': level('violation'),
        'warning_level': level('warning'),
        'disagreements': [record for record in records if not (record['agree_violation'] and record['agree_warning'])],
        'records': records,
    }
