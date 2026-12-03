"""Track B: compile competency questions to SPARQL and score the answers."""
from __future__ import annotations

import json
from typing import Any

from rdflib import Graph, URIRef

from .model import expand
from .projection import DCAT, DCTERMS, bound, dataset_id, encode_value, project_catalogue
from .testbed import Testbed, expected_answers, humanise, instantiate

REGIMES = ('strict', 'realistic')
SH_NS = 'http://www.w3.org/ns/shacl#'
FREE_TEXT_PATH = f'(<{DCTERMS.title}>|<{DCTERMS.description}>|<{DCAT.keyword}>)'


def _quote(text: str) -> str:
    return json.dumps(str(text), ensure_ascii=False)


def compile_query(clauses: list[dict[str, Any]], binding: dict[str, Any], regime: str) -> dict[str, Any]:
    """Compile one intent to SPARQL from a binding. Queries are never hand-written."""
    patterns: list[str] = []
    unbound_keys: list[str] = []
    answerable = True
    for index, clause in enumerate(clauses):
        row = bound(binding, clause['key'])
        variable = f'?v{index}'
        if row is not None:
            path = '/'.join(f'<{expand(step)}>' for step in row['path'])
            patterns.append(f'  ?d {path} {variable} .')
            if clause['op'] == 'equals':
                encoded = encode_value(clause['key'], clause['value'], row.get('encoding', 'literal'))
                patterns.append(f'  FILTER(LCASE(STR({variable})) = {_quote(str(encoded).lower())})')
            elif clause['op'] == 'contains':
                patterns.append(f'  FILTER(CONTAINS(LCASE(STR({variable})), {_quote(str(clause["value"]).lower())}))')
            continue
        unbound_keys.append(clause['key'])
        if regime == 'realistic' and clause['op'] != 'exists':
            patterns.append(f'  ?d {FREE_TEXT_PATH} {variable} .')
            patterns.append(f'  FILTER(CONTAINS(LCASE(STR({variable})), {_quote(humanise(clause["value"]).lower())}))')
        else:
            answerable = False
    sparql = None
    if answerable:
        sparql = 'SELECT DISTINCT ?d WHERE {\n  ?d a <' + str(DCAT.Dataset) + '> .\n' + '\n'.join(patterns) + '\n}'
    return {'sparql': sparql, 'structured': not unbound_keys, 'unbound_keys': unbound_keys, 'answerable': answerable}


def score_sets(returned: list[str], expected: list[str]) -> dict[str, float]:
    returned_set, expected_set = set(returned), set(expected)
    hits = len(returned_set & expected_set)
    if not returned_set and not expected_set:
        return {'precision': 1.0, 'recall': 1.0, 'f1': 1.0}
    precision = hits / len(returned_set) if returned_set else 0.0
    recall = hits / len(expected_set) if expected_set else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {'precision': round(precision, 4), 'recall': round(recall, 4), 'f1': round(f1, 4)}


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def validate_records(catalogue: Graph, shapes: Graph | None) -> dict[str, Any]:
    """Check projected records against the profile's own shapes."""
    if shapes is None:
        return {'status': 'skipped', 'reason': 'no shapes available'}
    try:
        from pyshacl import validate
    except ImportError:
        return {'status': 'skipped', 'reason': 'pyshacl is not installed'}
    _, report, _ = validate(catalogue, shacl_graph=shapes, inference='none', advanced=False)
    results = []
    for result in report.subjects(URIRef(SH_NS + 'resultSeverity'), None):
        focus = report.value(result, URIRef(SH_NS + 'focusNode'))
        results.append({
            'focus': dataset_id(focus) if str(focus).startswith('https://example.org/testbed/dataset/') else str(focus),
            'path': str(report.value(result, URIRef(SH_NS + 'resultPath')) or ''),
            'severity': str(report.value(result, URIRef(SH_NS + 'resultSeverity'))).rsplit('#', 1)[-1],
        })
    violations = [item for item in results if item['severity'] == 'Violation']
    return {
        'status': 'checked',
        'violation_count': len(violations),
        'warning_count': sum(1 for item in results if item['severity'] == 'Warning'),
        'records_with_violations': sorted({item['focus'] for item in violations}),
        'results': sorted(results, key=lambda item: (item['focus'], item['path'])),
    }


def run_profile(testbed: Testbed, binding: dict[str, Any], shapes: Graph | None = None) -> dict[str, Any]:
    """Run every question against one profile, under both regimes."""
    unconfirmed = [key for key, row in (binding.get('keys') or {}).items() if row and row.get('confirmed') is False]
    regimes: dict[str, Any] = {}
    for regime in REGIMES:
        catalogue = project_catalogue(testbed.fact_sheets, binding, regime)
        question_results = []
        for question in testbed.questions:
            if question.get('kind', 'retrieval') != 'retrieval':
                continue
            for instance in instantiate(question):
                expected = expected_answers(testbed.fact_sheets, instance['clauses'])
                compiled = compile_query(instance['clauses'], binding, regime)
                returned: list[str] = []
                if compiled['sparql']:
                    returned = sorted({dataset_id(row[0]) for row in catalogue.query(compiled['sparql'])})
                question_results.append({
                    'question_id': question['id'],
                    'text': question.get('text', ''),
                    'split': question.get('split', 'development'),
                    'instance': instance['instance'],
                    'params': instance['params'],
                    **compiled,
                    'expected': expected,
                    'returned': returned,
                    'missed': sorted(set(expected) - set(returned)),
                    'false_hits': sorted(set(returned) - set(expected)),
                    **score_sets(returned, expected),
                })
        regimes[regime] = {
            'questions': question_results,
            'summary': summarise(question_results),
            'record_validation': validate_records(catalogue, shapes) if regime == 'strict' else None,
            'triple_count': len(catalogue),
        }
    keys = binding.get('keys') or {}
    assessment = []
    for question in testbed.questions:
        if question.get('kind') == 'assessment':
            needs = question.get('needs', [])
            available = [key for key in needs if bound(binding, key)]
            assessment.append({
                'question_id': question['id'],
                'text': question.get('text', ''),
                'split': question.get('split', 'development'),
                'needs': needs,
                'available': available,
                'field_availability': round(len(available) / len(needs), 4) if needs else None,
            })
    return {
        'profile': binding.get('profile'),
        'binding': binding,
        'unconfirmed_binding_keys': unconfirmed,
        'bound_key_count': sum(1 for row in keys.values() if row and row.get('path')),
        'key_count': len(keys),
        'regimes': regimes,
        'assessment_tasks': assessment,
        'task_field_availability': _mean([item['field_availability'] for item in assessment if item['field_availability'] is not None]),
    }


def summarise(question_results: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for split in ('all', 'development', 'held_out'):
        rows = [row for row in question_results if split == 'all' or row['split'] == split]
        summary[split] = {
            'query_count': len(rows),
            'answerability': _mean([1.0 if row['structured'] else 0.0 for row in rows]),
            'precision': _mean([row['precision'] for row in rows]),
            'recall': _mean([row['recall'] for row in rows]),
            'f1': _mean([row['f1'] for row in rows]),
        }
    return summary


def normalised_gain(generated: float | None, baseline: float | None, reference: float | None) -> float | None:
    """Where the generated profile lands between the baseline (0) and the reference (1)."""
    if generated is None or baseline is None or reference is None or reference == baseline:
        return None
    return round((generated - baseline) / (reference - baseline), 4)


def run_discovery(
    testbed: Testbed,
    roles: dict[str, str],
    shapes: dict[str, Graph | None] | None = None,
    profile_sizes: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Run all profiles. ``roles`` maps role (baseline, generated, reference) to binding name."""
    profiles = {
        role: run_profile(testbed, testbed.bindings[name], (shapes or {}).get(role))
        for role, name in roles.items()
        if name in testbed.bindings
    }
    comparison: dict[str, Any] = {}
    for regime in REGIMES:
        comparison[regime] = {}
        for split in ('all', 'development', 'held_out'):
            f1 = {role: result['regimes'][regime]['summary'][split]['f1'] for role, result in profiles.items()}
            comparison[regime][split] = {
                'f1': f1,
                'answerability': {role: result['regimes'][regime]['summary'][split]['answerability'] for role, result in profiles.items()},
                'normalised_discovery_gain': normalised_gain(f1.get('generated'), f1.get('baseline'), f1.get('reference')),
            }
    return {
        'testbed': {
            'path': testbed.path,
            'fact_sheet_count': len(testbed.fact_sheets),
            'question_count': len(testbed.questions),
            'held_out_question_count': sum(1 for question in testbed.questions if question.get('split') == 'held_out'),
            'fact_keys': testbed.fact_keys(),
        },
        'roles': roles,
        'profile_sizes': profile_sizes or {},
        'comparison': comparison,
        'profiles': profiles,
    }
