"""Write the result file and a Markdown report that carries the same figures."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_result(result: dict[str, Any], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return path


def _fmt(value: Any) -> str:
    if value is None:
        return 'n/a'
    if isinstance(value, float):
        return f'{value:.2f}'
    return str(value)


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join('---' for _ in headers) + ' |']
    lines += ['| ' + ' | '.join(_fmt(cell).replace('|', '\\|') for cell in row) + ' |' for row in rows]
    return lines + ['']


def render_markdown(result: dict[str, Any]) -> str:
    manifest = result.get('manifest', {})
    lines = [
        f'# RQ2 evaluation report: {manifest.get("label", "run")}',
        '',
        f'Created {manifest.get("created_at", "")} with harness {manifest.get("harness_version", "")}, embedder `{manifest.get("embedder", "")}`.',
        '',
    ]
    for warning in manifest.get('warnings', []):
        lines.append(f'> Warning: {warning}')
    if manifest.get('warnings'):
        lines.append('')

    similarity = result.get('similarity')
    if similarity:
        metrics = similarity['metrics']
        lines += ['## Track A: semantic similarity', '', f'Scope: `{similarity["scope"]}`. Embedding threshold: {similarity["threshold"]}.', '']
        lines += _table(
            ['Metric', 'Precision', 'Recall', 'F1'],
            [
                ['Exact term', *(metrics['exact_term'][key] for key in ('precision', 'recall', 'f1'))],
                ['Soft term', *(metrics['soft_term'][key] for key in ('precision', 'recall', 'f1'))],
            ],
        )
        lines += _table(
            ['Metric', 'Value'],
            [
                ['Profile size (generated / reference)', f'{metrics["profile_size"]["generated"]} / {metrics["profile_size"]["reference"]}'],
                ['Matches (exact / declared / embedding)', f'{metrics["match_counts"]["exact"]} / {metrics["match_counts"]["declared"]} / {metrics["match_counts"]["embedding"]}'],
                ['Placement, same class', metrics['placement']['same_class']],
                ['Placement, same class or one hop', metrics['placement']['same_class_or_one_hop']],
                ['Obligation agreement', metrics['obligation']['agreement']],
                ['Generated stricter / looser', f'{metrics["obligation"]["generated_stricter"]} / {metrics["obligation"]["generated_looser"]}'],
                ['Min-count agreement', metrics['cardinality']['min_count_agreement']],
                ['Max-count agreement', metrics['cardinality']['max_count_agreement']],
                ['Range-kind agreement', metrics['range_kind_agreement']],
                ['Reuse-decision agreement', metrics['reuse_decision']['agreement']],
            ],
        )
        lines += ['### Matched terms', '']
        lines += _table(
            ['Generated', 'Reference', 'Pass', 'Weight', 'Differences'],
            [
                [m['generated']['curie'], m['reference']['curie'], m['pass'], m['weight'], ', '.join(m['differences']) or 'none']
                for m in similarity['matches']
            ],
        )
        lines += ['### Reference elements with no match', '']
        attribution = {item['element']: item for item in similarity.get('attribution', [])}
        lines += _table(
            ['Element', 'On class', 'Cause', 'Detail'],
            [
                [e['curie'], e['target_class_curie'], attribution.get(e['curie'], {}).get('cause', 'not attributed'), attribution.get(e['curie'], {}).get('detail', '')]
                for e in similarity['unmatched_reference']
            ],
        )
        lines += ['### Generated elements with no match', '']
        lines += _table(['Element', 'On class', 'Obligation'], [[e['curie'], e['target_class_curie'], e['obligation']] for e in similarity['unmatched_generated']])

    discovery = result.get('discovery')
    if discovery:
        lines += ['## Track B: discovery testing', '',
                  f'{discovery["testbed"]["fact_sheet_count"]} fact sheets, {discovery["testbed"]["question_count"]} questions '
                  f'({discovery["testbed"]["held_out_question_count"]} held out).', '']
        for regime, splits in discovery['comparison'].items():
            lines += [f'### Regime: {regime}', '']
            rows = []
            for split, values in splits.items():
                for role in ('baseline', 'generated', 'reference'):
                    if role in values['f1']:
                        rows.append([split, role, values['answerability'].get(role), values['f1'].get(role),
                                     values['normalised_discovery_gain'] if role == 'generated' else ''])
            lines += _table(['Split', 'Profile', 'Answerability', 'F1', 'Normalised gain'], rows)
        lines += ['### Per question (strict regime)', '']
        rows = []
        for role, profile in discovery['profiles'].items():
            for row in profile['regimes']['strict']['questions']:
                rows.append([row['question_id'], row['split'], role, 'yes' if row['structured'] else 'no', row['precision'], row['recall'], row['f1']])
        lines += _table(['Question', 'Split', 'Profile', 'Structured', 'P', 'R', 'F1'], sorted(rows, key=lambda r: (r[0], r[2])))

    behaviour = result.get('behaviour')
    if behaviour and behaviour.get('status') == 'checked':
        lines += ['## SHACL behaviour agreement', '', f'{behaviour["record_count"]} records, including mutants, over keys: {", ".join(behaviour["shared_keys"]) or "none"}.', '']
        lines += _table(
            ['Level', 'Agreement', "Cohen's kappa", 'Generated rejects', 'Reference rejects'],
            [[name, level['agreement'], level['cohen_kappa'], level['generated_rejects'], level['reference_rejects']]
             for name, level in (('Violation', behaviour['violation_level']), ('Warning', behaviour['warning_level']))],
        )

    trace = result.get('trace')
    if trace:
        metrics = trace['metrics']
        lines += ['## Trace check', '']
        lines += _table(
            ['Metric', 'Value'],
            [
                ['Backward completeness', metrics['backward_completeness']],
                ['Forward completeness', metrics['forward_completeness']],
                ['Decision coverage', metrics['decision_coverage']],
                ['Checks passed / failed / not applicable', f'{metrics["checks_passed"]} / {metrics["checks_failed"]} / {metrics["checks_not_applicable"]}'],
            ],
        )
        lines += _table(
            ['Check', 'Status', 'Passed', 'What it checks', 'First failure'],
            [
                [check['id'], check['status'], f'{check["passed"]} of {check["checked"]}', check['description'],
                 (f'{check["failures"][0]["item"]}: {check["failures"][0]["detail"]}' if check['failures'] else check.get('note', ''))]
                for check in trace['checks']
            ],
        )
    return '\n'.join(lines).rstrip() + '\n'


def write_report(result: dict[str, Any], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(result), encoding='utf-8')
    return path
