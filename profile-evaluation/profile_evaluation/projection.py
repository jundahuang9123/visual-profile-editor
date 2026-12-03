"""Turn a profile-neutral fact sheet into an RDF record under one profile's binding."""
from __future__ import annotations

import re
from typing import Any

from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef

from .model import expand
from .testbed import humanise

DCAT = Namespace('http://www.w3.org/ns/dcat#')
DCTERMS = Namespace('http://purl.org/dc/terms/')
RECORD_BASE = 'https://example.org/testbed/dataset/'
CONCEPT_BASE = 'https://example.org/testbed/concept/'


def dataset_iri(sheet_id: str) -> URIRef:
    return URIRef(RECORD_BASE + sheet_id)


def dataset_id(iri: Any) -> str:
    return str(iri)[len(RECORD_BASE):]


def encode_value(key: str, value: Any, encoding: str) -> URIRef | Literal:
    """Encode a fact value the same way for records and for queries."""
    text = str(value)
    if encoding == 'iri':
        if text.startswith(('http://', 'https://', 'urn:')):
            return URIRef(text)
        return URIRef(f'{CONCEPT_BASE}{key}/{re.sub(r"[^A-Za-z0-9_.-]", "_", text)}')
    return Literal(text)


def bound(binding: dict[str, Any], key: str) -> dict[str, Any] | None:
    row = (binding.get('keys') or {}).get(key)
    return row if row and row.get('path') else None


def project_sheet(
    sheet: dict[str, Any],
    binding: dict[str, Any],
    regime: str = 'strict',
    drop_key: str | None = None,
    wrong_kind_key: str | None = None,
) -> Graph:
    """Build one dataset record.

    ``regime`` decides what happens to facts the profile cannot express:
    ``strict`` drops them, ``realistic`` writes them as free-text keywords.
    ``drop_key`` and ``wrong_kind_key`` create mutants for the behaviour check.
    """
    graph = Graph()
    node = dataset_iri(sheet['id'])
    for type_curie in binding.get('dataset_types') or ['dcat:Dataset']:
        graph.add((node, RDF.type, URIRef(expand(type_curie))))
    graph.add((node, RDF.type, DCAT.Dataset))
    graph.add((node, DCTERMS.title, Literal(sheet.get('title', sheet['id']))))
    if sheet.get('description'):
        graph.add((node, DCTERMS.description, Literal(sheet['description'])))
    for keyword in sheet.get('keywords', []):
        graph.add((node, DCAT.keyword, Literal(str(keyword))))

    intermediates: dict[tuple, BNode] = {}
    for fact in sheet.get('facts', []):
        key = fact['key']
        if key == drop_key:
            continue
        row = bound(binding, key)
        if row is None:
            if regime == 'realistic':
                graph.add((node, DCAT.keyword, Literal(humanise(fact.get('label') or fact['value']))))
            continue
        encoding = row.get('encoding', 'literal')
        if key == wrong_kind_key:
            encoding = 'literal' if encoding == 'iri' else 'iri'
        subject: URIRef | BNode = node
        path = [URIRef(expand(step)) for step in row['path']]
        node_types = row.get('node_types') or []
        for index, step in enumerate(path[:-1]):
            # Facts that share a path prefix share the intermediate node (one distribution, one anchor).
            prefix = tuple(path[: index + 1])
            intermediate = intermediates.get(prefix)
            if intermediate is None:
                intermediate = intermediates[prefix] = BNode()
                graph.add((subject, step, intermediate))
                if index < len(node_types):
                    graph.add((intermediate, RDF.type, URIRef(expand(node_types[index]))))
            subject = intermediate
        graph.add((subject, path[-1], encode_value(key, fact['value'], encoding)))
    return graph


def project_catalogue(fact_sheets: list[dict[str, Any]], binding: dict[str, Any], regime: str = 'strict') -> Graph:
    catalogue = Graph()
    for sheet in fact_sheets:
        catalogue += project_sheet(sheet, binding, regime)
    return catalogue
