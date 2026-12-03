"""Three-pass, one-to-one matching between the statements of two profiles."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .embedding import Embedder, LexicalEmbedder, cosine
from .model import ProfileStatement, expand


@dataclass
class Match:
    generated_index: int
    reference_index: int
    match_pass: str  # exact | declared | embedding
    weight: float
    similarity: float | None = None
    relation: str | None = None


def text_card(statement: ProfileStatement) -> str:
    """Short text used for soft matching: label, definition, range."""
    range_text = statement.range_kind if statement.range_kind != 'enum' else 'controlled vocabulary ' + ' '.join(statement.value_set)
    return ' . '.join(part for part in (statement.label, statement.local_name, statement.text, range_text) if part)


def assignment(scores: list[list[float]]) -> list[tuple[int, int]]:
    """Optimal one-to-one assignment that maximises the total score (Hungarian method)."""
    if not scores or not scores[0]:
        return []
    rows, cols = len(scores), len(scores[0])
    transposed = rows > cols
    if transposed:
        scores = [[scores[row][col] for row in range(rows)] for col in range(cols)]
        rows, cols = cols, rows
    high = max(max(row) for row in scores)
    cost = [[high - value for value in row] for row in scores]
    infinity = float('inf')
    u = [0.0] * (rows + 1)
    v = [0.0] * (cols + 1)
    column_owner = [0] * (cols + 1)
    way = [0] * (cols + 1)
    for row in range(1, rows + 1):
        column_owner[0] = row
        current = 0
        minimum = [infinity] * (cols + 1)
        used = [False] * (cols + 1)
        while True:
            used[current] = True
            owner = column_owner[current]
            delta = infinity
            next_column = 0
            for col in range(1, cols + 1):
                if used[col]:
                    continue
                reduced = cost[owner - 1][col - 1] - u[owner] - v[col]
                if reduced < minimum[col]:
                    minimum[col] = reduced
                    way[col] = current
                if minimum[col] < delta:
                    delta = minimum[col]
                    next_column = col
            for col in range(cols + 1):
                if used[col]:
                    u[column_owner[col]] += delta
                    v[col] -= delta
                else:
                    minimum[col] -= delta
            current = next_column
            if column_owner[current] == 0:
                break
        while True:
            previous = way[current]
            column_owner[current] = column_owner[previous]
            current = previous
            if current == 0:
                break
    pairs = [(column_owner[col] - 1, col - 1) for col in range(1, cols + 1) if column_owner[col]]
    return sorted((col, row) if transposed else (row, col) for row, col in pairs)


def load_equivalences(entries: list[dict[str, Any]] | None) -> dict[frozenset[str], str]:
    """Index declared relations by the unordered pair of expanded IRIs."""
    index: dict[frozenset[str], str] = {}
    for entry in entries or []:
        left, right = expand(entry.get('a')), expand(entry.get('b'))
        if left and right:
            index[frozenset((left, right))] = str(entry.get('relation') or 'equivalent')
    return index


def match_profiles(
    generated: list[ProfileStatement],
    reference: list[ProfileStatement],
    embedder: Embedder | None = None,
    equivalences: list[dict[str, Any]] | None = None,
    threshold: float = 0.5,
    subproperty_credit: float = 0.5,
) -> tuple[list[Match], list[dict[str, Any]]]:
    """Pair statements in three passes. Returns matches and all embedding candidates.

    Each pass only sees what earlier passes left unmatched, and every statement
    is matched at most once.
    """
    embedder = embedder or LexicalEmbedder()
    matches: list[Match] = []
    free_generated = set(range(len(generated)))
    free_reference = set(range(len(reference)))

    # Pass 1: exact. Same IRI for standard terms, same local name for extensions.
    by_key: dict[str, list[int]] = {}
    for index in sorted(free_reference):
        by_key.setdefault(reference[index].match_key, []).append(index)
    for preference in ('target_class', 'root_class', None):
        for g_index in sorted(free_generated):
            candidates = [r for r in by_key.get(generated[g_index].match_key, []) if r in free_reference]
            if preference:
                wanted = getattr(generated[g_index], preference)
                candidates = [r for r in candidates if getattr(reference[r], preference) == wanted]
            if candidates:
                matches.append(Match(g_index, candidates[0], 'exact', 1.0))
                free_generated.discard(g_index)
                free_reference.discard(candidates[0])

    # Pass 2: declared equivalence or sub-property relation.
    relations = load_equivalences(equivalences)
    if relations:
        for g_index in sorted(free_generated):
            for r_index in sorted(free_reference):
                relation = relations.get(frozenset((generated[g_index].property, reference[r_index].property)))
                if relation:
                    weight = 1.0 if relation == 'equivalent' else subproperty_credit
                    matches.append(Match(g_index, r_index, 'declared', weight, relation=relation))
                    free_generated.discard(g_index)
                    free_reference.discard(r_index)
                    break

    # Pass 3: embedding similarity with an optimal one-to-one assignment.
    candidates: list[dict[str, Any]] = []
    left, right = sorted(free_generated), sorted(free_reference)
    if left and right:
        left_vectors = embedder.embed([text_card(generated[index]) for index in left])
        right_vectors = embedder.embed([text_card(reference[index]) for index in right])
        scores = [[cosine(a, b) for b in right_vectors] for a in left_vectors]
        for row, col in assignment(scores):
            score = round(scores[row][col], 4)
            candidates.append({'generated_index': left[row], 'reference_index': right[col], 'similarity': score})
            if score >= threshold:
                matches.append(Match(left[row], right[col], 'embedding', score, similarity=score))
    return matches, candidates
