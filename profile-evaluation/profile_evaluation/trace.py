"""Trace check: audit the provenance chain of a generated profile.

    source artefact -> evidence unit -> requirement -> review decision
        -> profile change -> review decision -> LinkML element -> SHACL property shape

The check needs no reference profile. It reports gaps; it does not repair them.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from rdflib import Graph, URIRef

from .loaders import annotation_value, from_shacl, split_ids
from .model import compact, expand

INCLUDED_STATUSES = {'accepted', 'candidate'}
HUMAN_DECISIONS = {'accepted', 'rejected'}


def _normalise(text: str) -> str:
    return re.sub(r'\s+', ' ', text).strip()


def _check(check_id: str, group: str, description: str, checked: int, failures: list[dict[str, Any]], note: str = '') -> dict[str, Any]:
    failed_items = len({json.dumps(failure.get('item'), sort_keys=True, default=str) for failure in failures})
    return {
        'id': check_id,
        'group': group,
        'description': description,
        'status': 'not_applicable' if checked == 0 and not failures else ('fail' if failures else 'pass'),
        'checked': checked,
        'passed': max(checked - failed_items, 0),
        'failures': failures,
        'note': note,
    }


def _skipped(check_id: str, group: str, description: str, note: str) -> dict[str, Any]:
    return {'id': check_id, 'group': group, 'description': description, 'status': 'not_applicable',
            'checked': 0, 'passed': 0, 'failures': [], 'note': note}


def _json_path(document: Any, locator: str) -> tuple[bool, Any]:
    current = document
    for name, index in re.findall(r'\.([A-Za-z_][\w-]*)|\[(\d+)\]', locator):
        try:
            current = current[name] if name else current[int(index)]
        except (KeyError, IndexError, TypeError):
            return False, None
    return True, current


class SourceResolver:
    """Resolve an evidence unit against its source artefact, by artefact kind."""

    def __init__(self, corpus: Path | None):
        self.corpus = corpus
        self._text: dict[str, str | None] = {}
        self._json: dict[str, Any] = {}
        self._graph: dict[str, Graph | None] = {}

    def text(self, name: str) -> str | None:
        if name not in self._text:
            path = self.corpus / name if self.corpus else None
            self._text[name] = path.read_text(encoding='utf-8', errors='ignore') if path and path.is_file() else None
        return self._text[name]

    def resolve(self, unit: dict[str, Any]) -> dict[str, str]:
        name = unit.get('artifact_name') or ''
        text = self.text(name)
        if text is None:
            return {'status': 'missing', 'detail': f'artefact {name!r} is not in the corpus'}
        kind = unit.get('artifact_kind') or ''
        locator = unit.get('locator') or ''
        content = unit.get('content') or unit.get('evidence_text') or ''
        if _normalise(content) and _normalise(content) in _normalise(text):
            return {'status': 'ok', 'detail': 'text found verbatim in the artefact'}
        if kind == 'aas-json' or locator.startswith('$'):
            return self._resolve_json(name, text, locator, content)
        if kind == 'dcat-rdf' or locator.startswith(('predicate:', 'object:', 'subject:', 'class:')):
            return self._resolve_rdf(name, text, locator)
        if kind == 'ifc':
            token = locator.split(':', 1)[-1]
            if token and token.lower() in text.lower():
                return {'status': 'ok', 'detail': f'locator token {token!r} found in the artefact'}
            return {'status': 'mismatch', 'detail': f'locator token {token!r} not found in the artefact'}
        if not locator:
            return {'status': 'missing', 'detail': 'evidence unit has no locator and its text is not verbatim'}
        return {'status': 'mismatch', 'detail': 'evidence text is not verbatim and no resolver exists for this locator'}

    def _resolve_json(self, name: str, text: str, locator: str, content: str) -> dict[str, str]:
        if name not in self._json:
            try:
                self._json[name] = json.loads(text)
            except json.JSONDecodeError:
                self._json[name] = None
        document = self._json[name]
        if document is None:
            return {'status': 'mismatch', 'detail': 'artefact is not valid JSON'}
        found, value = _json_path(document, locator)
        if not found:
            return {'status': 'mismatch', 'detail': f'locator {locator} does not resolve'}
        claimed = content.split(' = ', 1)[1].strip() if ' = ' in content else ''
        rendered = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if not claimed or claimed == str(value) or claimed in rendered:
            return {'status': 'ok', 'detail': f'locator {locator} resolves and the value matches'}
        return {'status': 'mismatch', 'detail': f'locator resolves but the value differs from {claimed!r}'}

    def _resolve_rdf(self, name: str, text: str, locator: str) -> dict[str, str]:
        role, _, iri = locator.partition(':')
        if name not in self._graph:
            graph: Graph | None = None
            for rdf_format in ('turtle', 'json-ld', 'xml'):
                try:
                    graph = Graph().parse(data=text, format=rdf_format)
                    break
                except Exception:  # noqa: BLE001 - try the next syntax
                    graph = None
            self._graph[name] = graph
        graph = self._graph[name]
        if graph is None:
            ok = iri in text
        else:
            node = URIRef(iri)
            pattern = {'predicate': (None, node, None), 'object': (None, None, node), 'subject': (node, None, None)}.get(role, (None, None, node))
            ok = pattern in graph
        if ok:
            return {'status': 'ok', 'detail': f'{role} {compact(iri)} is used in the artefact'}
        return {'status': 'mismatch', 'detail': f'{role} {iri} is not used in the artefact'}


def _status_history(requirement: dict[str, Any]) -> list[dict[str, Any]]:
    history = (requirement.get('provenance') or {}).get('editor_history') or []
    return [entry for entry in history if entry.get('field') == 'status' or entry.get('action') in {'approve', 'reject'}]


def _replay(package: dict[str, Any], service_path: Path | None) -> dict[str, Any]:
    """Regenerate the draft and shapes from the recorded change set and compare."""
    description = 'Generating again from the recorded change set gives the same artefacts.'
    if service_path and str(service_path) not in sys.path:
        sys.path.insert(0, str(service_path))
    try:
        from requirement_reuse_service.models import GenerateProfileDraftRequest, ProfileChangeSet
        from requirement_reuse_service.profile_generation import generate_profile_draft
    except Exception as exc:  # noqa: BLE001 - the service is an optional dependency here
        return _skipped('R3', 'run_identity', description, f'generator not importable: {exc}')
    try:
        change_set = ProfileChangeSet.model_validate(package['profile_change_set'])
        accepted_only = not any(
            change.get('review_status') == 'candidate' and annotation_value(slot, 'generated_from_change') == change['id']
            for change in package['profile_change_set'].get('changes', [])
            for slot in (package.get('profile_draft_linkml', {}).get('slots') or {}).values()
        )
        regenerated = generate_profile_draft(GenerateProfileDraftRequest(profile_change_set=change_set, accepted_only=accepted_only))
    except Exception as exc:  # noqa: BLE001
        return _check('R3', 'run_identity', description, 1, [{'item': 'replay', 'detail': f'replay raised {type(exc).__name__}: {exc}'}])
    failures = []
    recorded_draft = package.get('profile_draft_linkml') or {}
    if json.dumps(regenerated.profile_draft, sort_keys=True) != json.dumps(recorded_draft, sort_keys=True):
        recorded_slots, new_slots = recorded_draft.get('slots') or {}, regenerated.profile_draft.get('slots') or {}
        changed = sorted(name for name in recorded_slots.keys() | new_slots.keys() if recorded_slots.get(name) != new_slots.get(name))
        failures.append({'item': 'linkml', 'detail': f'regenerated LinkML differs from the package (slots that differ: {", ".join(changed) or "none; class or header level"})'})
    if _normalise(regenerated.shacl) != _normalise(package.get('shacl') or ''):
        failures.append({'item': 'shacl', 'detail': 'regenerated SHACL differs from the package'})
    return _check('R3', 'run_identity', description, 2, failures,
                  'Partial replay: change set to artefacts. Replaying requirement set to change set needs the reviewed requirement set in the package.')


def run_trace_check(
    rq1_export: dict[str, Any],
    package: dict[str, Any],
    corpus: str | Path | None = None,
    rq1_sha256: str | None = None,
    service_path: str | Path | None = None,
) -> dict[str, Any]:
    change_set = package.get('profile_change_set') or {}
    changes: list[dict[str, Any]] = change_set.get('changes') or []
    changes_by_id = {change['id']: change for change in changes}
    draft = package.get('profile_draft_linkml') or {}
    slots: dict[str, Any] = draft.get('slots') or {}
    prefixes = draft.get('prefixes') or {}
    requirements = {requirement['id']: requirement for requirement in rq1_export.get('requirements', [])}
    evidence_units = {unit['id']: unit for unit in rq1_export.get('evidence_units', [])}
    resolver = SourceResolver(Path(corpus) if corpus else None)
    shapes = from_shacl(package['shacl']) if package.get('shacl') else None
    included = [change for change in changes if change.get('review_status') in INCLUDED_STATUSES]
    checks: list[dict[str, Any]] = []

    # --- backward: every generated element is justified -----------------------
    failures = []
    for slot_name, slot in slots.items():
        change_id = annotation_value(slot, 'generated_from_change')
        change = changes_by_id.get(change_id)
        if change is None:
            failures.append({'item': slot_name, 'detail': f'names change {change_id!r}, which is not in the change set'})
        elif change.get('review_status') not in INCLUDED_STATUSES:
            failures.append({'item': slot_name, 'detail': f'change {change_id} has status {change.get("review_status")} but produced an element'})
    class_count = 0
    for class_name, class_def in (draft.get('classes') or {}).items():
        class_count += 1
        ids = split_ids(annotation_value(class_def, 'generated_from_requirements'))
        if not ids:
            failures.append({'item': class_name, 'detail': 'class names no source requirements'})
    checks.append(_check('B1', 'backward', 'Every slot and class in the draft names a change that exists and was included.', len(slots) + class_count, failures))

    failures = []
    shape_statements = shapes.statements if shapes else []
    for statement in shape_statements:
        change = changes_by_id.get(statement.provenance.get('change_id'))
        label = compact(statement.property)
        if change is None:
            failures.append({'item': label, 'detail': f'shape names change {statement.provenance.get("change_id")!r}, which is not in the change set'})
        elif set(statement.provenance.get('requirement_ids', [])) != set(change.get('source_requirement_ids', [])):
            failures.append({'item': label, 'detail': 'requirement ids on the shape differ from the change'})
    checks.append(_check('B2', 'backward', 'Every SHACL property shape names a change, with the same requirement ids as that change.', len(shape_statements), failures))

    failures = []
    slot_by_iri = {expand(slot.get('slot_uri'), prefixes): (name, slot) for name, slot in slots.items()}
    shape_by_iri = {statement.property: statement for statement in shape_statements}
    for iri in sorted(slot_by_iri.keys() | shape_by_iri.keys()):
        if iri not in shape_by_iri:
            failures.append({'item': compact(iri), 'detail': 'in LinkML but not in SHACL'})
        elif iri not in slot_by_iri:
            failures.append({'item': compact(iri), 'detail': 'in SHACL but not in LinkML'})
        elif annotation_value(slot_by_iri[iri][1], 'generated_from_change') != shape_by_iri[iri].provenance.get('change_id'):
            failures.append({'item': compact(iri), 'detail': 'LinkML and SHACL name different changes'})
    checks.append(_check('B3', 'backward', 'LinkML and SHACL describe the same elements with the same ids.', len(slot_by_iri.keys() | shape_by_iri.keys()), failures))

    failures, checked = [], 0
    for change in included:
        for requirement_id in change.get('source_requirement_ids', []):
            checked += 1
            requirement = requirements.get(requirement_id)
            if requirement is None:
                failures.append({'item': f'{change["id"]}/{requirement_id}', 'detail': 'requirement id does not resolve in the RQ1 export'})
            elif requirement.get('status') != 'approved':
                failures.append({'item': f'{change["id"]}/{requirement_id}', 'detail': f'requirement status in the RQ1 export is {requirement.get("status")!r}, not approved'})
    checks.append(_check('B4', 'backward', "Every change's requirement ids resolve in the RQ1 export, and those requirements are approved.", checked, failures))

    failures, checked = [], 0
    for change in included:
        checked += 1
        unresolved = [evidence_id for evidence_id in change.get('evidence_ids', []) if evidence_id not in evidence_units]
        expected: set[str] = set()
        for requirement_id in change.get('source_requirement_ids', []):
            for evidence in (requirements.get(requirement_id) or {}).get('source_evidence', []):
                expected.add(evidence.get('evidence_unit_id'))
        actual = set(change.get('evidence_ids', []))
        if unresolved:
            failures.append({'item': change['id'], 'detail': f'{len(unresolved)} evidence id(s) do not resolve: {", ".join(unresolved[:5])}'})
        elif not actual:
            failures.append({'item': change['id'], 'detail': 'change carries no evidence'})
        elif expected and actual != expected:
            failures.append({'item': change['id'], 'detail': f'evidence on the change differs from its requirements ({len(actual - expected)} extra, {len(expected - actual)} missing)'})
    checks.append(_check('B5', 'backward', "Every change's evidence ids resolve, and equal the evidence of its requirements.", checked, failures))

    used_evidence = sorted({evidence_id for change in included for evidence_id in change.get('evidence_ids', []) if evidence_id in evidence_units})
    source_status: dict[str, dict[str, str]] = {}
    if corpus:
        failures = []
        for evidence_id in used_evidence:
            source_status[evidence_id] = resolver.resolve(evidence_units[evidence_id])
            if source_status[evidence_id]['status'] != 'ok':
                unit = evidence_units[evidence_id]
                failures.append({'item': evidence_id, 'detail': f'{unit.get("artifact_name")} {unit.get("locator")}: {source_status[evidence_id]["detail"]}'})
        checks.append(_check('B6', 'backward', 'Every evidence unit names an artefact that is in the corpus, and its locator resolves there.', len(used_evidence), failures))
    else:
        checks.append(_skipped('B6', 'backward', 'Every evidence unit names an artefact that is in the corpus, and its locator resolves there.', 'no corpus directory was given'))

    failures = []
    for slot_name, slot in slots.items():
        change = changes_by_id.get(annotation_value(slot, 'generated_from_change'))
        if change is None:
            continue
        on_element = set(split_ids(annotation_value(slot, 'source_requirement_ids')))
        if on_element != set(change.get('source_requirement_ids', [])):
            failures.append({'item': slot_name, 'detail': 'requirement ids on the element differ from the change'})
        evidence_on_element = set(split_ids(annotation_value(slot, 'source_evidence_ids')))
        if evidence_on_element != set(change.get('evidence_ids', [])):
            failures.append({'item': slot_name, 'detail': f'element lists {len(evidence_on_element)} evidence ids, the change has {len(set(change.get("evidence_ids", [])))}'})
    checks.append(_check('B7', 'backward', 'The id lists written on the element equal the id lists on the change.', len(slots), failures,
                         'The generator keeps only the first 12 evidence ids on an element, so this fails for larger changes.'))

    # --- forward: nothing approved is dropped silently -------------------------
    approved_ids = sorted(
        {requirement_id for requirement_id, requirement in requirements.items() if requirement.get('status') == 'approved'}
        | {requirement_id for change in changes for requirement_id in change.get('source_requirement_ids', [])}
    )
    mapping: dict[str, list[dict[str, Any]]] = {}
    for row in package.get('provenance_mapping') or []:
        mapping.setdefault(row.get('requirement_id'), []).append(row)
    forward_outcomes, failures = [], []
    for requirement_id in approved_ids:
        rows = mapping.get(requirement_id, [])
        elements = [row['profile_element'] for row in rows if row.get('profile_element')]
        reasons = [row['reason'] for row in rows if row.get('reason')]
        related = [change for change in changes if requirement_id in change.get('source_requirement_ids', [])]
        outcome = {
            'requirement_id': requirement_id,
            'elements': elements,
            'recorded_reasons': reasons,
            'changes': [{'id': change['id'], 'review_status': change.get('review_status'), 'term': compact(expand(change.get('term_uri')))} for change in related],
            'status': 'element' if elements else ('recorded_exclusion' if reasons else 'unaccounted'),
        }
        forward_outcomes.append(outcome)
        if outcome['status'] == 'unaccounted':
            hint = '; '.join(f'{change["id"]} is {change.get("review_status")}' for change in related) or 'no change was proposed'
            failures.append({'item': requirement_id, 'detail': f'no element and no recorded reason in provenance_mapping ({hint})'})
    checks.append(_check('F1', 'forward', 'Every approved requirement leads to a change, or to a recorded exclusion with a reason code.', len(approved_ids), failures))

    failures = []
    produced = {annotation_value(slot, 'generated_from_change') for slot in slots.values()}
    produced_iris = set(slot_by_iri)
    for change in changes:
        has_element = change['id'] in produced or expand(change.get('term_uri')) in produced_iris
        explained = change.get('review_status') in {'rejected', 'needs_review'} or change.get('change_type') == 'add_usage_note'
        if not has_element and not explained:
            failures.append({'item': change['id'], 'detail': f'status {change.get("review_status")} but no element and no recorded reason'})
    checks.append(_check('F2', 'forward', 'Every change leads to an element, or carries a recorded reason.', len(changes), failures))

    description = 'In minimal mode, every discovered candidate term that was not selected is kept as an alternative.'
    if change_set.get('mode') == 'minimal':
        kept = {expand(change.get('term_uri')) for change in changes}
        kept |= {expand(term) for change in changes for term in change.get('alternative_terms', [])}
        discovered = change_set.get('discovered_candidate_terms') or []
        failures = [{'item': term, 'detail': 'discovered but neither selected nor kept as an alternative'} for term in discovered if expand(term) not in kept]
        checks.append(_check('F3', 'forward', description, len(discovered), failures))
    else:
        checks.append(_skipped('F3', 'forward', description, f'change set mode is {change_set.get("mode")!r}; the check applies to minimal mode'))

    # --- decisions --------------------------------------------------------------
    failures = []
    for requirement_id in approved_ids:
        requirement = requirements.get(requirement_id)
        if requirement is None:
            failures.append({'item': requirement_id, 'detail': 'requirement is not in the RQ1 export'})
        elif requirement.get('status') != 'approved':
            failures.append({'item': requirement_id, 'detail': f'used as approved, but the RQ1 export records status {requirement.get("status")!r}'})
        elif not _status_history(requirement):
            failures.append({'item': requirement_id, 'detail': 'approved, but no history entry records who approved it and when'})
    checks.append(_check('D1', 'decisions', 'Every requirement status change has a history entry.', len(approved_ids), failures))

    failures = []
    history = change_set.get('review_history') or []
    decided = [change for change in changes if change.get('review_status') in HUMAN_DECISIONS]
    for change in decided:
        entries = [entry for entry in history if entry.get('profile_change_id') == change['id']]
        if not entries:
            failures.append({'item': change['id'], 'detail': f'status {change.get("review_status")} with no review history entry'})
        elif entries[-1].get('new_status') != change.get('review_status'):
            failures.append({'item': change['id'], 'detail': 'last history entry does not match the current status'})
    checks.append(_check('D2', 'decisions', 'Every change review status has a history entry.', len(decided), failures))

    failures, checked = [], 0
    for requirement in requirements.values():
        for merged_id in requirement.get('merged_from') or []:
            checked += 1
            if merged_id not in requirements:
                failures.append({'item': f'{requirement["id"]}/{merged_id}', 'detail': 'merged_from id does not resolve'})
    checks.append(_check('D3', 'decisions', 'The ids in merged_from resolve.', checked, failures))

    # --- run identity -----------------------------------------------------------
    failures = []
    set_id = package.get('source_requirement_set_id')
    export_ids = {rq1_export.get('id'), rq1_export.get('requirement_set_id')} - {None}
    package_hash = package.get('source_requirement_set_sha256')
    if not set_id:
        failures.append({'item': 'package', 'detail': 'source_requirement_set_id is empty'})
    elif export_ids and set_id not in export_ids:
        failures.append({'item': 'package', 'detail': f'names requirement set {set_id}, the RQ1 export is {sorted(export_ids)}'})
    if not package_hash:
        failures.append({'item': 'package', 'detail': 'no content hash of the requirement set is recorded'})
    elif rq1_sha256 and package_hash != rq1_sha256:
        failures.append({'item': 'package', 'detail': 'recorded hash does not match the RQ1 export given'})
    if not export_ids:
        failures.append({'item': 'rq1_export', 'detail': 'the RQ1 export has no id'})
    checks.append(_check('R1', 'run_identity', 'The package names its requirement set by id and content hash.', 3, failures))

    failures = []
    corpus_files = rq1_export.get('corpus_files') or rq1_export.get('source_artifacts') or []
    if not corpus_files:
        failures.append({'item': 'rq1_export', 'detail': 'no corpus file list with hashes is recorded'})
    else:
        for entry in corpus_files:
            if not entry.get('sha256'):
                failures.append({'item': entry.get('name'), 'detail': 'corpus file has no hash'})
            elif corpus and resolver.text(entry.get('name', '')) is not None:
                digest = hashlib.sha256((Path(corpus) / entry['name']).read_bytes()).hexdigest()
                if digest != entry['sha256']:
                    failures.append({'item': entry.get('name'), 'detail': 'corpus file hash differs from the recorded hash'})
    incomplete = []
    for requirement in requirements.values():
        provenance = requirement.get('provenance') or {}
        needs_model = provenance.get('strategy') in {'llm', 'hybrid'}
        if not provenance.get('strategy') or not provenance.get('extractor') or (needs_model and not (provenance.get('model_id') and provenance.get('prompt_version'))):
            incomplete.append(requirement['id'])
    if incomplete:
        failures.append({'item': 'requirements', 'detail': f'{len(incomplete)} requirement(s) lack strategy, extractor, model or prompt version: {", ".join(incomplete[:5])}'})
    checks.append(_check('R2', 'run_identity', 'The RQ1 export names its corpus files by name and hash, and records strategy, extractor, model and prompt version.', 2, failures))

    checks.append(_replay(package, Path(service_path) if service_path else None))

    # --- chains -----------------------------------------------------------------
    chains = []
    for slot_name, slot in slots.items():
        change_id = annotation_value(slot, 'generated_from_change')
        change = changes_by_id.get(change_id)
        iri = expand(slot.get('slot_uri'), prefixes)
        requirement_hops, evidence_hops = [], []
        for requirement_id in (change or {}).get('source_requirement_ids', []):
            requirement = requirements.get(requirement_id)
            requirement_hops.append({
                'id': requirement_id,
                'status': 'ok' if requirement else 'missing',
                'review_status': (requirement or {}).get('status'),
                'statement': (requirement or {}).get('normalized_statement') or (requirement or {}).get('description'),
                'type': (requirement or {}).get('requirement_type'),
                'has_decision_record': bool(requirement and _status_history(requirement)),
            })
        for evidence_id in (change or {}).get('evidence_ids', []):
            unit = evidence_units.get(evidence_id)
            source = source_status.get(evidence_id, {'status': 'not_checked', 'detail': ''}) if unit else {'status': 'missing', 'detail': 'evidence id does not resolve'}
            evidence_hops.append({
                'id': evidence_id,
                'status': 'ok' if unit else 'missing',
                'artifact': (unit or {}).get('artifact_name'),
                'kind': (unit or {}).get('artifact_kind'),
                'locator': (unit or {}).get('locator'),
                'content': (unit or {}).get('content'),
                'source_status': source['status'],
                'source_detail': source['detail'],
            })
        complete = (
            change is not None
            and bool(requirement_hops) and all(hop['status'] == 'ok' for hop in requirement_hops)
            and bool(evidence_hops) and all(hop['status'] == 'ok' and hop['source_status'] in {'ok', 'not_checked'} for hop in evidence_hops)
        )
        chains.append({
            'element': compact(iri),
            'slot_name': slot_name,
            'in_shacl': iri in shape_by_iri,
            'change': {'id': change_id, 'status': 'ok' if change else 'missing', 'review_status': (change or {}).get('review_status'),
                       'change_type': (change or {}).get('change_type'),
                       'has_decision_record': any(entry.get('profile_change_id') == change_id for entry in history)},
            'requirements': requirement_hops,
            'evidence': evidence_hops,
            'complete': complete,
        })

    applicable = [check for check in checks if check['status'] != 'not_applicable']
    decision_checked = sum(check['checked'] for check in checks if check['group'] == 'decisions' and check['id'] in {'D1', 'D2'})
    decision_passed = sum(check['passed'] for check in checks if check['group'] == 'decisions' and check['id'] in {'D1', 'D2'})
    accounted = sum(1 for outcome in forward_outcomes if outcome['status'] != 'unaccounted')
    metrics = {
        'backward_completeness': round(sum(1 for chain in chains if chain['complete']) / len(chains), 4) if chains else None,
        'forward_completeness': round(accounted / len(forward_outcomes), 4) if forward_outcomes else None,
        'decision_coverage': round(decision_passed / decision_checked, 4) if decision_checked else None,
        'checks_passed': sum(1 for check in applicable if check['status'] == 'pass'),
        'checks_failed': sum(1 for check in applicable if check['status'] == 'fail'),
        'checks_not_applicable': len(checks) - len(applicable),
        'orphans': {
            'elements_without_requirement': sum(1 for chain in chains if not chain['requirements']),
            'requirements_without_outcome': len(forward_outcomes) - accounted,
            'evidence_without_source': sum(1 for status in source_status.values() if status['status'] != 'ok'),
        },
        'element_count': len(chains),
        'approved_requirement_count': len(forward_outcomes),
        'evidence_unit_count': len(used_evidence),
    }
    return {'metrics': metrics, 'checks': checks, 'chains': chains, 'forward_outcomes': forward_outcomes}
