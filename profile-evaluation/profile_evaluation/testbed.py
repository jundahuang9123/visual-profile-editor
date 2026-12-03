"""Track B test assets: fact sheets, question intents, and bindings.

Fact sheets describe datasets without any profile vocabulary. Expected
answers are computed from the facts alone, so the ground truth cannot favour
any profile.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .embedding import Embedder, LexicalEmbedder, cosine
from .matching import text_card
from .model import ROOT_CLASSES, CanonicalProfile, compact


@dataclass
class Testbed:
    __test__ = False  # not a pytest test class
    fact_sheets: list[dict[str, Any]] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    bindings: dict[str, dict[str, Any]] = field(default_factory=dict)
    path: str = ''

    def fact_keys(self) -> dict[str, dict[str, Any]]:
        """Every fact key in the testbed with its need type and sample values."""
        keys: dict[str, dict[str, Any]] = {}
        for sheet in self.fact_sheets:
            for fact in sheet.get('facts', []):
                entry = keys.setdefault(fact['key'], {'need': fact.get('need', ''), 'values': []})
                if fact['value'] not in entry['values']:
                    entry['values'].append(fact['value'])
        return keys


def _load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding='utf-8'))


def load_testbed(path: str | Path) -> Testbed:
    root = Path(path)
    testbed = Testbed(path=str(root))
    for sheet_path in sorted((root / 'fact-sheets').glob('*.yaml')):
        content = _load_yaml(sheet_path)
        testbed.fact_sheets.extend(content if isinstance(content, list) else [content])
    questions = _load_yaml(root / 'questions.yaml') or []
    testbed.questions = questions.get('questions', []) if isinstance(questions, dict) else questions
    for binding_path in sorted((root / 'bindings').glob('*.yaml')):
        binding = _load_yaml(binding_path)
        testbed.bindings[binding.get('profile') or binding_path.stem] = binding
    ids = [sheet['id'] for sheet in testbed.fact_sheets]
    if len(ids) != len(set(ids)):
        raise ValueError('Fact sheet ids must be unique.')
    return testbed


def humanise(value: Any) -> str:
    """Free-text form of a fact value, as a person would type it in a keyword field."""
    text = str(value)
    if text.startswith(('http://', 'https://')):
        text = text.rstrip('/').rsplit('/', 1)[-1].rsplit('#', 1)[-1]
    return text.replace('_', ' ').replace('-', ' ').strip()


def instantiate(question: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand a question into one concrete query intent per parameter set."""
    instances = []
    for index, params in enumerate(question.get('params') or [{}]):
        clauses = []
        for clause in question.get('intent', []):
            value = clause.get('value')
            if 'param' in clause:
                value = params.get(clause['param'])
            clauses.append({'key': clause['key'], 'op': clause.get('op', 'equals'), 'value': value})
        instances.append({'instance': index, 'params': params, 'clauses': clauses})
    return instances


def clause_holds(sheet: dict[str, Any], clause: dict[str, Any]) -> bool:
    values = [fact['value'] for fact in sheet.get('facts', []) if fact['key'] == clause['key']]
    if clause['op'] == 'exists':
        return bool(values)
    wanted = str(clause['value']).lower()
    if clause['op'] == 'contains':
        return any(wanted in str(value).lower() for value in values)
    return any(str(value).lower() == wanted for value in values)


def expected_answers(fact_sheets: list[dict[str, Any]], clauses: list[dict[str, Any]]) -> list[str]:
    """Ground truth: datasets whose facts satisfy every clause. No RDF involved."""
    return sorted(sheet['id'] for sheet in fact_sheets if all(clause_holds(sheet, clause) for clause in clauses))


def check_held_out(testbed: Testbed, rq1_export: dict[str, Any] | None) -> list[str]:
    """Held-out questions must not have been extraction inputs."""
    if not rq1_export:
        return []
    seen = {str(task.get('statement', '')).strip().lower() for task in rq1_export.get('user_tasks', [])}
    return [
        question['id']
        for question in testbed.questions
        if question.get('split') == 'held_out' and str(question.get('text', '')).strip().lower() in seen
    ]


def propose_binding(
    profile: CanonicalProfile,
    testbed: Testbed,
    inherit: dict[str, Any] | None = None,
    embedder: Embedder | None = None,
    minimum_similarity: float = 0.2,
    name: str | None = None,
) -> dict[str, Any]:
    """Propose how a generated profile expresses each fact key.

    Rows inherited from the base binding are already confirmed. Proposed rows
    are marked ``confirmed: false`` and must be checked by a reviewer before a
    discovery run uses them.
    """
    embedder = embedder or LexicalEmbedder()
    keys: dict[str, Any] = {}
    statement_vectors = embedder.embed([text_card(statement) for statement in profile.statements])
    for key, meta in testbed.fact_keys().items():
        inherited = ((inherit or {}).get('keys') or {}).get(key)
        query = embedder.embed([f'{key} {meta["need"]}'.replace('_', ' ')])[0]
        scored = sorted(
            ((cosine(query, vector), statement) for vector, statement in zip(statement_vectors, profile.statements)),
            key=lambda item: -item[0],
        )
        if inherited:
            # The generated profile extends the base, so a base binding stays valid.
            row = {**inherited, 'confirmed': True, 'inherited': True}
            if scored and scored[0][0] >= minimum_similarity:
                row['proposed_alternative'] = {'property': compact(scored[0][1].property), 'similarity': round(scored[0][0], 4)}
            keys[key] = row
        elif scored and scored[0][0] >= minimum_similarity:
            similarity, statement = scored[0]
            row: dict[str, Any] = {
                'path': [compact(step) for step in statement.path],
                'encoding': 'iri' if statement.range_kind in {'iri', 'class'} else 'literal',
                'confirmed': False,
                'proposed_from': compact(statement.property),
                'similarity': round(similarity, 4),
            }
            if len(statement.path) > 1 and statement.target_class not in ROOT_CLASSES:
                row['node_types'] = [compact(statement.target_class)]
            keys[key] = row
        else:
            keys[key] = None
    return {
        'profile': name or profile.name,
        'dataset_types': list((inherit or {}).get('dataset_types') or ['dcat:Dataset']),
        'note': 'Proposed by script. Confirm each row (set confirmed: true) or set it to null before running discovery.',
        'keys': keys,
    }
