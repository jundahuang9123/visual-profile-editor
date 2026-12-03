"""Tests for the RQ2 evaluation harness (profile-evaluation/)."""
import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'profile-evaluation'))
sys.path.insert(0, str(ROOT / 'requirement-reuse-service'))

from profile_evaluation.behaviour import cohen_kappa  # noqa: E402
from profile_evaluation.discovery import compile_query, run_discovery, score_sets  # noqa: E402
from profile_evaluation.embedding import LexicalEmbedder, cosine  # noqa: E402
from profile_evaluation.loaders import delta_over_base, from_linkml, from_shacl, load_profile, self_consistency  # noqa: E402
from profile_evaluation.matching import assignment  # noqa: E402
from profile_evaluation.runner import EvaluationError, RunConfig, run_evaluation  # noqa: E402
from profile_evaluation.similarity import calibrate_threshold, compare_profiles  # noqa: E402
from profile_evaluation.testbed import Testbed, check_held_out, expected_answers, propose_binding  # noqa: E402
from profile_evaluation.trace import run_trace_check  # noqa: E402

PACKAGE = ROOT / 'examples' / 'rq2-exports' / 'rq2-profile-package-example.json'
RQ1 = ROOT / 'examples' / 'rq1-exports' / 'rq1-rules-example.json'
CORPUS = ROOT / 'examples' / 'requirement-corpus'
GOLD = ROOT / 'examples' / 'rq2-gold'
TESTBED = ROOT / 'examples' / 'discovery-testbed'


def schema(prefix: str, namespace: str, slots: dict, class_slots: dict | None = None) -> dict:
    """A small LinkML profile. ``class_slots`` maps class name to (class_uri, slot names)."""
    class_slots = class_slots or {'DatasetProfile': ('dcat:Dataset', list(slots))}
    return {
        'prefixes': {'dcat': 'http://www.w3.org/ns/dcat#', 'dcterms': 'http://purl.org/dc/terms/', prefix: namespace},
        'default_prefix': prefix,
        'classes': {name: {'class_uri': uri, 'slots': names} for name, (uri, names) in class_slots.items()},
        'slots': slots,
    }


def base_slots(prefix: str) -> dict:
    return {
        'license': {'slot_uri': 'dcterms:license', 'range': 'uri', 'required': True},
        'lifecyclePhase': {'slot_uri': f'{prefix}:hasLifecyclePhase', 'range': 'string', 'title': 'Lifecycle phase',
                           'description': 'Construction lifecycle phase of the dataset',
                           'annotations': {'obligation_level': {'value': 'recommended'}}},
        'aasSubmodel': {'slot_uri': f'{prefix}:hasAASSubmodel', 'range': 'uri', 'multivalued': True, 'title': 'AAS submodel',
                        'description': 'Asset administration shell submodel the dataset represents'},
    }


def profile(prefix: str = 'cx', namespace: str = 'https://w3id.org/cx#', slots: dict | None = None, **kwargs):
    return from_linkml(schema(prefix, namespace, slots or base_slots(prefix), **kwargs), prefix)


# --- matching and Track A ----------------------------------------------------------


def test_assignment_finds_the_optimal_one_to_one_pairing():
    assert assignment([[0.9, 0.8], [0.85, 0.1]]) == [(0, 1), (1, 0)]
    assert assignment([[0.1, 0.9, 0.3]]) == [(0, 1)]
    assert assignment([[0.2], [0.7], [0.4]]) == [(1, 0)]
    assert assignment([]) == []


def test_identical_profiles_score_one_on_every_metric():
    metrics = compare_profiles(profile(), profile())['metrics']
    assert metrics['exact_term'] == {'precision': 1.0, 'recall': 1.0, 'f1': 1.0}
    assert metrics['soft_term']['f1'] == 1.0
    assert metrics['placement']['same_class'] == 1.0
    assert metrics['obligation']['agreement'] == 1.0
    assert metrics['cardinality'] == {'min_count_agreement': 1.0, 'max_count_agreement': 1.0}
    assert metrics['range_kind_agreement'] == 1.0


def test_extension_namespace_is_ignored():
    """The same profile under two extension namespaces is the same profile."""
    other = profile('ex', 'https://example.org/vocab/')
    result = compare_profiles(profile(), other)
    assert result['metrics']['exact_term']['f1'] == 1.0
    assert result['metrics']['reuse_decision']['agreement'] == 1.0
    assert not result['unmatched_generated'] and not result['unmatched_reference']


def test_extension_local_names_match_across_naming_styles():
    slots = base_slots('ex')
    slots['aasSubmodel']['slot_uri'] = 'ex:has_aas_submodel'
    result = compare_profiles(profile(), profile('ex', 'https://example.org/vocab/', slots))
    assert result['metrics']['match_counts']['exact'] == 3


def test_disjoint_profiles_score_zero():
    left = profile(slots={'a': {'slot_uri': 'cx:alpha', 'title': 'alpha'}})
    right = profile(slots={'b': {'slot_uri': 'cx:zzzzqq', 'title': 'omega'}})
    metrics = compare_profiles(left, right, threshold=0.5)['metrics']
    assert metrics['exact_term']['f1'] == 0.0
    assert metrics['soft_term']['f1'] == 0.0


def test_moved_renamed_and_tightened_terms_give_the_expected_table():
    slots = base_slots('cx')
    slots['license']['required'] = False  # reference is looser, so generated is stricter
    slots['lifecyclePhase']['slot_uri'] = 'cx:lifecycleStage'  # renamed
    slots['lifecyclePhase']['title'] = 'Lifecycle stage'
    slots['anchor'] = {'slot_uri': 'cx:semanticAnchor', 'range': 'Anchor'}
    reference = profile(slots=slots, class_slots={
        'DatasetProfile': ('dcat:Dataset', ['license', 'lifecyclePhase', 'anchor']),
        'Anchor': ('cx:Anchor', ['aasSubmodel']),  # moved one hop away
    })
    result = compare_profiles(profile(), reference, threshold=0.3)
    by_generated = {match['generated']['curie']: match for match in result['matches']}

    assert by_generated['dcterms:license']['pass'] == 'exact'
    assert by_generated['dcterms:license']['differences']['obligation']['direction'] == 'stricter'
    assert by_generated['cx:hasLifecyclePhase']['pass'] == 'embedding'
    assert by_generated['cx:hasLifecyclePhase']['reference']['curie'] == 'cx:lifecycleStage'
    assert by_generated['cx:hasAASSubmodel']['differences']['placement']['same_root'] is True

    metrics = result['metrics']
    assert metrics['match_counts']['exact'] == 2 and metrics['match_counts']['embedding'] == 1
    assert metrics['exact_term']['precision'] == pytest.approx(2 / 3, abs=1e-3)
    assert metrics['soft_term']['f1'] > metrics['exact_term']['f1']
    assert metrics['placement']['same_class'] == pytest.approx(2 / 3, abs=1e-3)
    assert metrics['placement']['same_class_or_one_hop'] == 1.0
    assert metrics['obligation']['generated_stricter'] == 1
    assert [e['curie'] for e in result['unmatched_reference']] == ['cx:semanticAnchor']


def test_declared_subproperty_gets_partial_credit():
    left = profile(slots={'theme': {'slot_uri': 'dcat:theme'}})
    right = profile(slots={'subject': {'slot_uri': 'dcterms:subject'}})
    equivalences = [{'a': 'dcat:theme', 'b': 'dcterms:subject', 'relation': 'subproperty'}]
    result = compare_profiles(left, right, equivalences=equivalences, subproperty_credit=0.5)
    assert result['matches'][0]['pass'] == 'declared'
    assert result['metrics']['soft_term']['f1'] == 0.5
    assert result['metrics']['exact_term']['f1'] == 0.0


def test_lexical_embedder_is_deterministic_and_ranks_related_text_higher():
    embedder = LexicalEmbedder()
    phase, stage, licence = embedder.embed(['construction lifecycle phase', 'lifecycle stage of construction', 'open licence'])
    assert cosine(phase, stage) > cosine(phase, licence)
    assert embedder.embed(['hasLifecyclePhase']) == embedder.embed(['hasLifecyclePhase'])


def test_calibration_picks_a_threshold_that_separates_labelled_pairs():
    pairs = yaml.safe_load((GOLD / 'match-calibration.yaml').read_text())['pairs']
    calibration = calibrate_threshold(pairs)
    same = [item['similarity'] for item in calibration['scores'] if item['same']]
    different = [item['similarity'] for item in calibration['scores'] if not item['same']]
    assert min(same) > max(different), 'pilot calibration pairs should be separable by the lexical embedder'
    assert max(different) < calibration['threshold'] <= min(same)


# --- loaders -----------------------------------------------------------------------


def test_linkml_and_shacl_of_the_example_package_yield_the_same_statements():
    loaded = load_profile(PACKAGE)
    assert loaded.linkml and loaded.shacl and loaded.package
    assert self_consistency(loaded.linkml, loaded.shacl)['consistent'] is True
    assert {s.property for s in loaded.linkml.statements} == {s.property for s in loaded.shacl.statements}


def test_both_obligation_annotation_keys_are_normalised():
    slots = {
        'a': {'slot_uri': 'cx:a', 'annotations': {'obligation_level': {'value': 'recommended'}}},
        'b': {'slot_uri': 'cx:b', 'annotations': {'requirement_level': {'value': 'recommended'}}},
        'c': {'slot_uri': 'cx:c', 'required': True},
    }
    assert [s.obligation for s in profile(slots=slots).statements] == ['recommended', 'recommended', 'mandatory']


def test_shacl_severity_maps_back_to_obligation():
    shapes = """
        @prefix sh: <http://www.w3.org/ns/shacl#> . @prefix dcat: <http://www.w3.org/ns/dcat#> . @prefix ex: <https://example.org/> .
        ex:S a sh:NodeShape ; sh:targetClass dcat:Dataset ;
          sh:property [ sh:path ex:a ; sh:minCount 1 ; sh:severity sh:Violation ] ,
                      [ sh:path ex:b ; sh:nodeKind sh:IRI ; sh:severity sh:Warning ] ,
                      [ sh:path ex:c ; sh:severity sh:Info ; sh:in ( "x" "y" ) ] .
    """
    by_name = {s.local_name: s for s in from_shacl(shapes).statements}
    assert (by_name['a'].obligation, by_name['a'].min_count) == ('mandatory', 1)
    assert (by_name['b'].obligation, by_name['b'].range_kind) == ('recommended', 'iri')
    assert (by_name['c'].obligation, by_name['c'].value_set) == ('optional', ['x', 'y'])


def test_delta_keeps_only_added_or_changed_statements():
    base = profile(slots={'license': {'slot_uri': 'dcterms:license', 'range': 'uri'}, 'title': {'slot_uri': 'dcterms:title'}})
    delta = delta_over_base(profile(slots={**base_slots('cx'), 'title': {'slot_uri': 'dcterms:title'}}), base)
    kinds = {s.local_name: s.delta_kind for s in delta.statements}
    assert kinds == {'license': 'changed', 'haslifecyclephase': 'added', 'hasaassubmodel': 'added'}


# --- Track B -----------------------------------------------------------------------


def small_testbed() -> Testbed:
    sheets = [
        {'id': 'd1', 'title': 'Pump data', 'description': 'Operation data.', 'keywords': ['k'],
         'facts': [{'need': 'lifecycle_phase', 'key': 'phase', 'value': 'operation'}]},
        {'id': 'd2', 'title': 'Bridge model', 'description': 'Design model.', 'keywords': ['k'],
         'facts': [{'need': 'lifecycle_phase', 'key': 'phase', 'value': 'design'}]},
        # Distractor: the text says "operation" but the phase is design.
        {'id': 'd3', 'title': 'Manual for operation', 'description': 'Written during design.', 'keywords': ['k'],
         'facts': [{'need': 'lifecycle_phase', 'key': 'phase', 'value': 'design'}]},
    ]
    questions = [
        {'id': 'q1', 'text': 'Which datasets cover a phase?', 'split': 'development',
         'intent': [{'key': 'phase', 'op': 'equals', 'param': 'phase'}], 'params': [{'phase': 'operation'}]},
        {'id': 'q2', 'text': 'Which datasets state a phase?', 'split': 'held_out', 'intent': [{'key': 'phase', 'op': 'exists'}]},
        {'id': 'q3', 'text': 'Check phase before download.', 'split': 'held_out', 'kind': 'assessment', 'needs': ['phase', 'license']},
    ]
    bindings = {
        'dcat-ap-baseline': {'profile': 'dcat-ap-baseline', 'keys': {'phase': None}},
        'reference': {'profile': 'reference', 'keys': {'phase': {'path': ['cx:hasLifecyclePhase'], 'encoding': 'literal'}}},
        'generated': {'profile': 'generated', 'keys': {'phase': {'path': ['dcat:theme'], 'encoding': 'iri', 'confirmed': True}}},
    }
    return Testbed(fact_sheets=sheets, questions=questions, bindings=bindings)


def test_expected_answers_come_from_facts_alone():
    testbed = small_testbed()
    assert expected_answers(testbed.fact_sheets, [{'key': 'phase', 'op': 'equals', 'value': 'operation'}]) == ['d1']
    assert expected_answers(testbed.fact_sheets, [{'key': 'phase', 'op': 'exists', 'value': None}]) == ['d1', 'd2', 'd3']


def test_discovery_scores_structured_and_keyword_search_by_hand():
    result = run_discovery(small_testbed(), {'baseline': 'dcat-ap-baseline', 'reference': 'reference', 'generated': 'generated'})

    def row(role, regime, question):
        return next(r for r in result['profiles'][role]['regimes'][regime]['questions'] if r['question_id'] == question)

    # A bound key gives an exact structured answer, whichever property carries it.
    for role in ('reference', 'generated'):
        assert row(role, 'strict', 'q1')['returned'] == ['d1']
        assert row(role, 'strict', 'q1')['structured'] is True
        assert row(role, 'strict', 'q2')['f1'] == 1.0
    # Plain DCAT-AP cannot express the phase: unanswerable when strict.
    assert row('baseline', 'strict', 'q1')['sparql'] is None
    assert row('baseline', 'strict', 'q1')['f1'] == 0.0
    # With free-text fallback it finds d1 but also the distractor d3: precision 0.5.
    realistic = row('baseline', 'realistic', 'q1')
    assert realistic['returned'] == ['d1', 'd3'] and realistic['false_hits'] == ['d3']
    assert (realistic['precision'], realistic['recall']) == (0.5, 1.0)
    # An existence question has no keyword fallback.
    assert row('baseline', 'realistic', 'q2')['answerable'] is False

    strict = result['comparison']['strict']['all']
    assert strict['f1'] == {'baseline': 0.0, 'reference': 1.0, 'generated': 1.0}
    assert strict['normalised_discovery_gain'] == 1.0
    assert result['profiles']['reference']['task_field_availability'] == 0.5
    assert result['profiles']['baseline']['task_field_availability'] == 0.0


def test_score_sets_edge_cases():
    assert score_sets([], []) == {'precision': 1.0, 'recall': 1.0, 'f1': 1.0}
    assert score_sets(['a'], []) == {'precision': 0.0, 'recall': 1.0, 'f1': 0.0}
    assert score_sets([], ['a'])['recall'] == 0.0


def test_compiled_query_uses_the_binding_path():
    binding = {'keys': {'aas': {'path': ['cx:semanticAnchor', 'cx:hasAASSubmodel'], 'encoding': 'iri'}}}
    compiled = compile_query([{'key': 'aas', 'op': 'equals', 'value': 'https://example.org/x'}], binding, 'strict')
    assert '<https://w3id.org/cx#semanticAnchor>/<https://w3id.org/cx#hasAASSubmodel>' in compiled['sparql']
    assert compiled['structured'] is True


def test_held_out_questions_must_not_be_extraction_inputs():
    testbed = small_testbed()
    assert check_held_out(testbed, {'user_tasks': [{'statement': 'Which datasets cover a phase?'}]}) == []
    assert check_held_out(testbed, {'user_tasks': [{'statement': 'which datasets state a phase?'}]}) == ['q2']


def test_proposed_bindings_are_unconfirmed_and_inherited_ones_are_kept():
    testbed = small_testbed()
    testbed.fact_sheets[0]['facts'].append({'need': 'descriptive_metadata', 'key': 'publisher', 'value': 'x'})
    inherit = {'keys': {'publisher': {'path': ['dcterms:publisher'], 'encoding': 'iri'}}}
    binding = propose_binding(profile(), testbed, inherit)
    assert binding['keys']['phase']['proposed_from'] == 'cx:hasLifecyclePhase'
    assert binding['keys']['phase']['confirmed'] is False
    assert binding['keys']['publisher']['inherited'] is True and binding['keys']['publisher']['confirmed'] is True


def test_cohen_kappa():
    assert cohen_kappa([(True, True), (False, False)]) == 1.0
    assert cohen_kappa([(True, False), (False, True)]) == -1.0
    assert cohen_kappa([]) is None


# --- trace check -------------------------------------------------------------------


def complete_trace_fixture(tmp_path: Path):
    """A package from the real generator, plus the records a complete trace needs."""
    from requirement_reuse_service.models import GenerateProfileChangesRequest, RQ2ExportRequest
    from requirement_reuse_service.profile_generation import build_rq2_package, generate_profile_changes
    from test_profile_generation import make_requirement

    corpus = tmp_path / 'corpus'
    corpus.mkdir()
    (corpus / 'stakeholder-needs.md').write_text('Datasets must state a licence.\nevidence for R1\n', encoding='utf-8')
    requirement = make_requirement('R1', terms=['dcterms:license'])
    change_set = generate_profile_changes(GenerateProfileChangesRequest(requirements=[requirement]))
    stamp = {'timestamp': '2026-01-01T00:00:00Z', 'reviewer_id': 'reviewer-1', 'session_id': 's1'}
    for change in change_set.changes:
        change_set.review_history.append({**stamp, 'action': 'accept_profile_change', 'profile_change_id': change.id,
                                          'old_status': change.review_status, 'new_status': 'accepted'})
        change.review_status = 'accepted'
    package = build_rq2_package(RQ2ExportRequest(profile_change_set=change_set, source_requirement_set_id='rs-1')).model_dump()

    record = requirement.model_dump()
    record['provenance'] = {'strategy': 'rules', 'extractor': 'rule-based-v1',
                            'editor_history': [{**stamp, 'field': 'status', 'old_value': 'candidate', 'new_value': 'approved', 'action': 'approve'}]}
    rq1 = {
        'id': 'rs-1',
        'requirements': [record],
        'evidence_units': [{'id': 'ev-R1', 'source_id': 'src-1', 'artifact_name': 'stakeholder-needs.md',
                            'artifact_kind': 'text', 'locator': 'sentence:2', 'content': 'evidence for R1'}],
        'corpus_files': [{'name': 'stakeholder-needs.md', 'sha256': hashlib.sha256((corpus / 'stakeholder-needs.md').read_bytes()).hexdigest()}],
    }
    package['source_requirement_set_sha256'] = 'recorded-hash'
    return rq1, package, corpus


def statuses(result: dict) -> dict:
    return {check['id']: check['status'] for check in result['checks']}


def test_complete_trace_passes_every_check(tmp_path):
    rq1, package, corpus = complete_trace_fixture(tmp_path)
    result = run_trace_check(rq1, package, corpus, service_path=ROOT / 'requirement-reuse-service')
    failed = {check['id']: check['failures'] for check in result['checks'] if check['status'] == 'fail'}
    assert failed == {}
    assert result['metrics']['backward_completeness'] == 1.0
    assert result['metrics']['forward_completeness'] == 1.0
    assert result['metrics']['decision_coverage'] == 1.0
    chain = result['chains'][0]
    assert chain['complete'] and chain['evidence'][0]['source_status'] == 'ok'


@pytest.mark.parametrize('check_id', ['B1', 'B2', 'B4', 'B5', 'B6', 'B7', 'F1', 'D1', 'D2', 'R1', 'R2'])
def test_each_broken_link_fails_its_own_check(tmp_path, check_id):
    rq1, package, corpus = complete_trace_fixture(tmp_path)
    slot = next(iter(package['profile_draft_linkml']['slots'].values()))
    change = package['profile_change_set']['changes'][0]
    if check_id == 'B1':
        slot['annotations']['generated_from_change']['value'] = 'pchg-unknown'
    elif check_id == 'B2':
        package['shacl'] = package['shacl'].replace('requirement(s) R1', 'requirement(s) R9')
    elif check_id == 'B4':
        rq1['requirements'][0]['status'] = 'candidate'
    elif check_id == 'B5':
        change['evidence_ids'].append('ev-unknown')
    elif check_id == 'B6':
        rq1['evidence_units'][0]['content'] = 'text that is not in the source file'
    elif check_id == 'B7':
        slot['annotations']['source_evidence_ids']['value'] = ''
    elif check_id == 'F1':
        package['provenance_mapping'] = []
    elif check_id == 'D1':
        rq1['requirements'][0]['provenance']['editor_history'] = []
    elif check_id == 'D2':
        package['profile_change_set']['review_history'] = []
    elif check_id == 'R1':
        package['source_requirement_set_id'] = None
    elif check_id == 'R2':
        rq1['corpus_files'] = []
    result = run_trace_check(rq1, package, corpus)
    assert statuses(result)[check_id] == 'fail'


def test_recorded_exclusion_reason_satisfies_the_forward_check(tmp_path):
    rq1, package, corpus = complete_trace_fixture(tmp_path)
    package['provenance_mapping'] = [{'requirement_id': 'R1', 'profile_element': None, 'outcome': 'excluded', 'reason': 'needs_review'}]
    result = run_trace_check(rq1, package, corpus)
    assert statuses(result)['F1'] == 'pass'
    assert result['forward_outcomes'][0]['status'] == 'recorded_exclusion'


def test_trace_check_on_committed_examples_reports_the_known_gaps():
    result = run_trace_check(json.loads(RQ1.read_text()), json.loads(PACKAGE.read_text()), CORPUS,
                             service_path=ROOT / 'requirement-reuse-service')
    by_id = statuses(result)
    # Id links hold and every evidence unit resolves in its source file.
    assert all(by_id[check] == 'pass' for check in ('B1', 'B2', 'B3', 'B5', 'B6', 'B7', 'F2'))
    # Decisions and run identity are not recorded in the committed examples.
    assert all(by_id[check] == 'fail' for check in ('B4', 'F1', 'D1', 'D2', 'R1', 'R2'))
    assert result['metrics']['backward_completeness'] == 1.0
    assert result['metrics']['forward_completeness'] == 0.875


def test_structured_evidence_is_resolved_through_its_locator(tmp_path):
    from profile_evaluation.trace import SourceResolver

    (tmp_path / 'shell.json').write_text(json.dumps({'submodels': [{'idShort': 'TechnicalData'}]}), encoding='utf-8')
    (tmp_path / 'meta.ttl').write_text('<https://e.org/d> <http://purl.org/dc/terms/license> <https://e.org/l> .', encoding='utf-8')
    resolver = SourceResolver(tmp_path)
    unit = {'artifact_name': 'shell.json', 'artifact_kind': 'aas-json', 'locator': '$.submodels[0].idShort', 'content': 'idShort = TechnicalData'}
    assert resolver.resolve(unit)['status'] == 'ok'
    assert resolver.resolve({**unit, 'content': 'idShort = Other'})['status'] == 'mismatch'
    assert resolver.resolve({**unit, 'locator': '$.submodels[3].idShort'})['status'] == 'mismatch'
    rdf = {'artifact_name': 'meta.ttl', 'artifact_kind': 'dcat-rdf', 'locator': 'predicate:http://purl.org/dc/terms/license', 'content': 'used 1 time(s)'}
    assert resolver.resolve(rdf)['status'] == 'ok'
    assert resolver.resolve({**rdf, 'locator': 'predicate:http://purl.org/dc/terms/rights'})['status'] == 'mismatch'
    assert resolver.resolve({**unit, 'artifact_name': 'absent.json'})['status'] == 'missing'


# --- full runs ---------------------------------------------------------------------


def test_full_run_on_committed_pilot_assets():
    pytest.importorskip('pyshacl')
    result = run_evaluation(RunConfig(generated=str(PACKAGE), reference=str(GOLD), rq1=str(RQ1), corpus=str(CORPUS), testbed=str(TESTBED)))
    assert set(result['manifest']['parts']) == {'similarity', 'discovery', 'behaviour', 'trace'}
    assert result['manifest']['inputs']['generated']['sha256']
    assert result['similarity']['metrics']['match_counts']['exact'] == 4
    assert {item['cause'] for item in result['similarity']['attribution']} <= {
        'not_extracted', 'not_approved', 'wrong_term', 'held_for_review', 'no_change_proposed', 'no_gold_link'}
    comparison = result['discovery']['comparison']['strict']['held_out']['f1']
    assert comparison['baseline'] < comparison['generated'] < comparison['reference']
    assert result['behaviour']['status'] == 'checked'
    # The result file carries every item, not just totals.
    assert result['discovery']['profiles']['generated']['regimes']['strict']['questions'][0]['expected'] is not None
    assert result['trace']['chains'][0]['evidence'][0]['content']
    json.dumps(result)


def test_unconfirmed_generated_binding_blocks_a_discovery_run(tmp_path):
    testbed = tmp_path / 'testbed'
    for part in ('fact-sheets', 'bindings'):
        (testbed / part).mkdir(parents=True)
    source = small_testbed()
    (testbed / 'fact-sheets' / 'sheets.yaml').write_text(yaml.safe_dump(source.fact_sheets))
    (testbed / 'questions.yaml').write_text(yaml.safe_dump({'questions': source.questions}))
    bindings = copy.deepcopy(source.bindings)
    bindings['generated']['keys']['phase']['confirmed'] = False
    for name, binding in bindings.items():
        (testbed / 'bindings' / f'{name}.yaml').write_text(yaml.safe_dump(binding))
    config = RunConfig(generated=str(PACKAGE), reference=str(GOLD), testbed=str(testbed), parts=['discovery'])
    with pytest.raises(EvaluationError, match='unconfirmed'):
        run_evaluation(config)
    config.allow_unconfirmed_bindings = True
    assert any('dry run' in warning for warning in run_evaluation(config)['manifest']['warnings'])


def test_cli_writes_result_and_report(tmp_path):
    out = tmp_path / 'result.json'
    completed = subprocess.run(
        [sys.executable, str(ROOT / 'scripts' / 'evaluate_rq2.py'), 'trace', '--generated', str(PACKAGE),
         '--rq1', str(RQ1), '--corpus', str(CORPUS), '--out', str(out)],
        capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(out.read_text())['trace']['metrics']['checks_failed'] == 6
    assert '## Trace check' in out.with_suffix('.md').read_text()


# --- backend routes ----------------------------------------------------------------


def test_backend_routes_run_list_and_serve_results(tmp_path, monkeypatch):
    pytest.importorskip('pyshacl')
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.evaluation_routes import evaluation_router

    monkeypatch.setenv('VPE_EVALUATION_DIR', str(tmp_path / 'runs'))
    api = FastAPI()
    api.include_router(evaluation_router(ROOT))
    client = TestClient(api)

    assert all(item['exists'] for item in client.get('/api/evaluation/defaults').json()['inputs'].values())
    assert client.get('/api/evaluation/runs').json() == {'runs': []}

    created = client.post('/api/evaluation/runs', json={'label': 'route test'})
    assert created.status_code == 200, created.text
    run_id = created.json()['id']
    assert set(created.json()['result']['manifest']['parts']) == {'similarity', 'discovery', 'behaviour', 'trace'}

    listed = client.get('/api/evaluation/runs').json()['runs']
    assert [run['id'] for run in listed] == [run_id]
    assert listed[0]['summary']['trace']['checks_failed'] == 6
    assert client.get(f'/api/evaluation/runs/{run_id}').json()['trace']['chains']

    assert client.get('/api/evaluation/runs/missing').status_code == 404
    assert client.get('/api/evaluation/runs/..%2Fsecret').status_code in {400, 404}
    assert client.post('/api/evaluation/runs', json={'reference': '../outside'}).status_code == 400
    # A package posted by the workbench is evaluated instead of the committed example.
    package = json.loads(PACKAGE.read_text())
    package['profile_draft_linkml']['slots'].pop('provenance')
    package['profile_draft_linkml']['classes']['ConstructionDatasetProfile']['slots'].remove('provenance')
    posted = client.post('/api/evaluation/runs', json={'label': 'posted', 'parts': ['similarity'], 'package': package})
    assert posted.json()['result']['similarity']['metrics']['profile_size']['generated'] == 4
