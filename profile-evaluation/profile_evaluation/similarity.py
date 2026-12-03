"""Track A: semantic similarity between two profiles."""
from __future__ import annotations

from typing import Any

from .embedding import Embedder, LexicalEmbedder, cosine, tokenize
from .matching import Match, match_profiles
from .model import OBLIGATION_RANK, CanonicalProfile, ProfileStatement, compact, expand

GOLD_MATCH_THRESHOLD = 0.35  # same containment threshold as scripts/evaluate_rq1.py


def prf(matched_weight: float, generated_count: int, reference_count: int) -> dict[str, float | None]:
    precision = matched_weight / generated_count if generated_count else None
    recall = matched_weight / reference_count if reference_count else None
    if precision is None or recall is None:
        f1 = None
    else:
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        'precision': None if precision is None else round(precision, 4),
        'recall': None if recall is None else round(recall, 4),
        'f1': None if f1 is None else round(f1, 4),
    }


def share(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def constraint_differences(generated: ProfileStatement, reference: ProfileStatement) -> dict[str, Any]:
    differences: dict[str, Any] = {}
    if generated.obligation != reference.obligation:
        direction = 'stricter' if OBLIGATION_RANK[generated.obligation] > OBLIGATION_RANK[reference.obligation] else 'looser'
        differences['obligation'] = {'generated': generated.obligation, 'reference': reference.obligation, 'direction': direction}
    if generated.min_count != reference.min_count:
        differences['min_count'] = {'generated': generated.min_count, 'reference': reference.min_count}
    if generated.max_count != reference.max_count:
        differences['max_count'] = {'generated': generated.max_count, 'reference': reference.max_count}
    if generated.range_kind != reference.range_kind:
        differences['range_kind'] = {'generated': generated.range_kind, 'reference': reference.range_kind}
    if generated.target_class != reference.target_class:
        differences['placement'] = {
            'generated': compact(generated.target_class),
            'reference': compact(reference.target_class),
            'same_root': generated.root_class == reference.root_class,
        }
    if generated.value_set or reference.value_set:
        left, right = set(generated.value_set), set(reference.value_set)
        overlap = len(left & right) / len(left | right) if left | right else 1.0
        if overlap < 1.0:
            differences['value_set'] = {'jaccard': round(overlap, 4), 'only_generated': sorted(left - right), 'only_reference': sorted(right - left)}
    return differences


def compare_profiles(
    generated: CanonicalProfile,
    reference: CanonicalProfile,
    embedder: Embedder | None = None,
    equivalences: list[dict[str, Any]] | None = None,
    threshold: float = 0.5,
    subproperty_credit: float = 0.5,
) -> dict[str, Any]:
    """Match two profiles and compute every Track A metric."""
    embedder = embedder or LexicalEmbedder()
    gen, ref = generated.statements, reference.statements
    matches, candidates = match_profiles(gen, ref, embedder, equivalences, threshold, subproperty_credit)

    exact = [match for match in matches if match.match_pass == 'exact']
    pairs = [(gen[match.generated_index], ref[match.reference_index], match) for match in matches]
    matched_count = len(pairs)

    obligation_same = sum(1 for g, r, _ in pairs if g.obligation == r.obligation)
    stricter = sum(1 for g, r, _ in pairs if OBLIGATION_RANK[g.obligation] > OBLIGATION_RANK[r.obligation])
    looser = sum(1 for g, r, _ in pairs if OBLIGATION_RANK[g.obligation] < OBLIGATION_RANK[r.obligation])
    value_pairs = [(set(g.value_set), set(r.value_set)) for g, r, _ in pairs if g.value_set or r.value_set]
    jaccards = [len(a & b) / len(a | b) for a, b in value_pairs if a | b]
    reuse_table = {'standard_standard': 0, 'standard_extension': 0, 'extension_standard': 0, 'extension_extension': 0}
    for g, r, _ in pairs:
        reuse_table[f'{g.origin}_{r.origin}'] += 1

    def soft_at(limit: float) -> dict[str, Any]:
        weight = sum(match.weight for match in matches if match.match_pass != 'embedding')
        kept = [candidate for candidate in candidates if candidate['similarity'] >= limit]
        weight += sum(candidate['similarity'] for candidate in kept)
        return {'threshold': round(limit, 2), 'embedding_matches': len(kept), **prf(weight, len(gen), len(ref))}

    metrics = {
        'profile_size': {'generated': len(gen), 'reference': len(ref)},
        'match_counts': {
            'exact': len(exact),
            'declared': sum(1 for match in matches if match.match_pass == 'declared'),
            'embedding': sum(1 for match in matches if match.match_pass == 'embedding'),
            'unmatched_generated': len(gen) - matched_count,
            'unmatched_reference': len(ref) - matched_count,
        },
        'exact_term': prf(len(exact), len(gen), len(ref)),
        'soft_term': prf(sum(match.weight for match in matches), len(gen), len(ref)),
        'soft_term_sensitivity': [soft_at(max(0.0, threshold - 0.1)), soft_at(threshold), soft_at(min(1.0, threshold + 0.1))],
        'placement': {
            'same_class': share(sum(1 for g, r, _ in pairs if g.target_class == r.target_class), matched_count),
            'same_class_or_one_hop': share(sum(1 for g, r, _ in pairs if g.root_class == r.root_class), matched_count),
        },
        'obligation': {
            'agreement': share(obligation_same, matched_count),
            'generated_stricter': stricter,
            'generated_looser': looser,
        },
        'cardinality': {
            'min_count_agreement': share(sum(1 for g, r, _ in pairs if g.min_count == r.min_count), matched_count),
            'max_count_agreement': share(sum(1 for g, r, _ in pairs if g.max_count == r.max_count), matched_count),
        },
        'range_kind_agreement': share(sum(1 for g, r, _ in pairs if g.range_kind == r.range_kind), matched_count),
        'value_set_overlap': {
            'pairs_with_value_sets': len(value_pairs),
            'mean_jaccard': round(sum(jaccards) / len(jaccards), 4) if jaccards else None,
        },
        'reuse_decision': {
            'table_generated_reference': reuse_table,
            'agreement': share(reuse_table['standard_standard'] + reuse_table['extension_extension'], matched_count),
        },
    }

    matched_generated = {match.generated_index for match in matches}
    matched_reference = {match.reference_index for match in matches}
    return {
        'embedder': embedder.name,
        'threshold': threshold,
        'subproperty_credit': subproperty_credit,
        'metrics': metrics,
        'matches': [
            {
                'pass': match.match_pass,
                'weight': round(match.weight, 4),
                'similarity': match.similarity,
                'relation': match.relation,
                'generated': g.to_dict(),
                'reference': r.to_dict(),
                'differences': constraint_differences(g, r),
            }
            for g, r, match in pairs
        ],
        'unmatched_generated': [gen[index].to_dict() for index in range(len(gen)) if index not in matched_generated],
        'unmatched_reference': [ref[index].to_dict() for index in range(len(ref)) if index not in matched_reference],
        'embedding_candidates': [
            {
                'generated': compact(gen[candidate['generated_index']].property),
                'reference': compact(ref[candidate['reference_index']].property),
                'similarity': candidate['similarity'],
                'accepted': candidate['similarity'] >= threshold,
            }
            for candidate in candidates
        ],
    }


def calibrate_threshold(pairs: list[dict[str, Any]], embedder: Embedder | None = None) -> dict[str, Any]:
    """Pick the embedding threshold that best separates labelled same/different pairs."""
    embedder = embedder or LexicalEmbedder()
    scored = []
    for pair in pairs:
        left, right = embedder.embed([str(pair['a']), str(pair['b'])])
        scored.append((cosine(left, right), bool(pair['same'])))
    best = {'threshold': 0.5, 'f1': -1.0}
    for step in range(5, 96, 5):
        limit = step / 100
        true_positive = sum(1 for score, same in scored if score >= limit and same)
        false_positive = sum(1 for score, same in scored if score >= limit and not same)
        false_negative = sum(1 for score, same in scored if score < limit and same)
        denominator = 2 * true_positive + false_positive + false_negative
        f1 = 2 * true_positive / denominator if denominator else 0.0
        if f1 > best['f1']:
            best = {'threshold': limit, 'f1': round(f1, 4)}
    return {
        'embedder': embedder.name,
        'pair_count': len(scored),
        'threshold': best['threshold'],
        'f1_at_threshold': best['f1'],
        'scores': [{'a': pair['a'], 'b': pair['b'], 'same': bool(pair['same']), 'similarity': round(score, 4)} for pair, (score, _) in zip(pairs, scored)],
    }


def _containment(gold_statement: str, candidate_statement: str) -> float:
    gold_tokens = set(tokenize(gold_statement))
    return len(gold_tokens & set(tokenize(candidate_statement))) / len(gold_tokens) if gold_tokens else 0.0


def attribute_misses(
    unmatched_reference: list[dict[str, Any]],
    element_provenance: list[dict[str, Any]],
    gold_requirements: list[dict[str, Any]],
    rq1_export: dict[str, Any] | None,
    package: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Assign each missed reference element to the pipeline stage that lost it."""
    provenance = {expand(entry.get('element')): entry for entry in element_provenance}
    gold = {str(item.get('id')): str(item.get('statement', '')) for item in gold_requirements}
    requirements = (rq1_export or {}).get('requirements', [])
    changes = ((package or {}).get('profile_change_set') or {}).get('changes', [])
    changes_by_requirement: dict[str, list[dict[str, Any]]] = {}
    for change in changes:
        for requirement_id in change.get('source_requirement_ids', []):
            changes_by_requirement.setdefault(requirement_id, []).append(change)

    results = []
    for element in unmatched_reference:
        entry = provenance.get(element['property'])
        result: dict[str, Any] = {'element': element['curie'], 'gold_requirement_ids': [], 'cause': 'no_gold_link', 'detail': ''}
        if entry is None:
            result['detail'] = 'The reference element is not linked to a gold requirement.'
            results.append(result)
            continue
        gold_ids = [str(item) for item in entry.get('gold_requirement_ids', [])]
        result['gold_requirement_ids'] = gold_ids
        extracted: list[dict[str, Any]] = []
        for gold_id in gold_ids:
            for requirement in requirements:
                statement = requirement.get('normalized_statement') or requirement.get('description') or ''
                if _containment(gold.get(gold_id, ''), statement) >= GOLD_MATCH_THRESHOLD:
                    extracted.append(requirement)
        extracted_ids = list(dict.fromkeys(requirement['id'] for requirement in extracted))
        result['extracted_requirement_ids'] = extracted_ids
        if not extracted_ids:
            result.update(cause='not_extracted', detail='No extracted requirement matches the gold requirement.')
        else:
            approved = [
                requirement_id
                for requirement_id in extracted_ids
                if requirement_id in changes_by_requirement
                or any(req['id'] == requirement_id and req.get('status') == 'approved' for req in requirements)
            ]
            proposed = [change for requirement_id in approved for change in changes_by_requirement.get(requirement_id, [])]
            if not approved:
                result.update(cause='not_approved', detail='Extracted, but not approved in review.')
            elif not proposed:
                result.update(cause='no_change_proposed', detail='Approved, but no profile change was generated.')
            elif all(change.get('review_status') != 'accepted' for change in proposed):
                result.update(cause='held_for_review', detail='A change was proposed but not accepted.')
                result['change_ids'] = [change['id'] for change in proposed]
            else:
                selected = [compact(expand(change.get('term_uri'))) for change in proposed if change.get('review_status') == 'accepted']
                result.update(cause='wrong_term', detail=f'Approved, but a different term was selected: {", ".join(filter(None, selected))}.')
                result['change_ids'] = [change['id'] for change in proposed]
        results.append(result)
    return results
