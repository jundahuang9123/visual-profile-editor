"""Canonical profile model shared by every part of the harness.

Profiles are never compared as YAML or Turtle text. Loaders reduce both
LinkML and SHACL to a list of :class:`ProfileStatement`.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

DEFAULT_PREFIXES: dict[str, str] = {
    'dcat': 'http://www.w3.org/ns/dcat#',
    'dcterms': 'http://purl.org/dc/terms/',
    'dct': 'http://purl.org/dc/terms/',
    'prov': 'http://www.w3.org/ns/prov#',
    'skos': 'http://www.w3.org/2004/02/skos/core#',
    'foaf': 'http://xmlns.com/foaf/0.1/',
    'vcard': 'http://www.w3.org/2006/vcard/ns#',
    'xsd': 'http://www.w3.org/2001/XMLSchema#',
    'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
    'sh': 'http://www.w3.org/ns/shacl#',
    'cx': 'https://w3id.org/cx#',
    'linkml': 'https://w3id.org/linkml/',
}

# Shared vocabularies. A property from one of these is a "standard" term and is
# matched by IRI. Anything else is an "extension" and is matched by meaning,
# whatever namespace it lives in.
STANDARD_NAMESPACES: tuple[str, ...] = (
    'http://www.w3.org/ns/dcat#',
    'http://purl.org/dc/terms/',
    'http://purl.org/dc/elements/1.1/',
    'http://www.w3.org/ns/prov#',
    'http://www.w3.org/2004/02/skos/core#',
    'http://xmlns.com/foaf/0.1/',
    'http://www.w3.org/2006/vcard/ns#',
    'http://www.w3.org/2000/01/rdf-schema#',
    'http://www.w3.org/ns/adms#',
    'http://www.w3.org/ns/odrl/2/',
)

ROOT_CLASSES: tuple[str, ...] = (
    'http://www.w3.org/ns/dcat#Dataset',
    'http://www.w3.org/ns/dcat#Distribution',
    'http://www.w3.org/ns/dcat#Catalog',
    'http://www.w3.org/ns/dcat#DataService',
)

OBLIGATION_RANK = {'optional': 0, 'recommended': 1, 'mandatory': 2}


def expand(value: str | None, prefixes: dict[str, str] | None = None) -> str | None:
    """Expand a CURIE to a full IRI. Full IRIs and unknown prefixes pass through."""
    if value is None:
        return None
    value = str(value).strip()
    if value.startswith(('http://', 'https://', 'urn:')):
        return value
    if ':' in value:
        prefix, local = value.split(':', 1)
        merged = {**DEFAULT_PREFIXES, **(prefixes or {})}
        if prefix in merged:
            return merged[prefix] + local
    return value


def split_iri(iri: str) -> tuple[str, str]:
    """Return ``(namespace, local_name)`` for an IRI."""
    for separator in ('#', '/', ':'):
        if separator in iri:
            head, tail = iri.rsplit(separator, 1)
            if tail:
                return head + separator, tail
    return '', iri


def normalise_local_name(name: str) -> str:
    """Lower-case and strip separators so ``hasAASSubmodel`` equals ``has_aas_submodel``."""
    return re.sub(r'[^a-z0-9]', '', name.lower())


def compact(iri: str | None, prefixes: dict[str, str] | None = None) -> str | None:
    """Readable CURIE for reports. Falls back to the IRI."""
    if iri is None:
        return None
    merged = {**DEFAULT_PREFIXES, **(prefixes or {})}
    best: tuple[int, str] | None = None
    for prefix, namespace in merged.items():
        if prefix == 'dct':
            continue
        if iri.startswith(namespace) and (best is None or len(namespace) > best[0]):
            best = (len(namespace), f'{prefix}:{iri[len(namespace):]}')
    return best[1] if best else iri


def origin_of(iri: str) -> str:
    return 'standard' if iri.startswith(STANDARD_NAMESPACES) else 'extension'


@dataclass
class ProfileStatement:
    """One constraint a profile places on one property of one class."""

    target_class: str
    property: str
    path: list[str] = field(default_factory=list)
    root_class: str | None = None
    local_name: str = ''
    origin: str = 'extension'
    range_kind: str = 'literal'  # literal | iri | class | enum
    range_value: str | None = None
    min_count: int = 0
    max_count: int | None = None  # None means unbounded
    obligation: str = 'optional'
    value_set: list[str] = field(default_factory=list)
    label: str = ''
    text: str = ''
    delta_kind: str | None = None  # added | changed, set by delta_over_base
    provenance: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.path:
            self.path = [self.property]
        if self.root_class is None:
            self.root_class = self.target_class
        if not self.local_name:
            self.local_name = normalise_local_name(split_iri(self.property)[1])
        self.origin = origin_of(self.property)
        if not self.label:
            self.label = split_iri(self.property)[1]

    @property
    def key(self) -> tuple[str, str]:
        return (self.target_class, self.property)

    @property
    def match_key(self) -> str:
        """Standard terms match by IRI; extension terms by local name, namespace ignored."""
        return self.property if self.origin == 'standard' else f'ext:{self.local_name}'

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data['curie'] = compact(self.property)
        data['target_class_curie'] = compact(self.target_class)
        data['root_class_curie'] = compact(self.root_class)
        return data


@dataclass
class CanonicalProfile:
    name: str
    statements: list[ProfileStatement] = field(default_factory=list)
    source: str = ''
    notes: list[str] = field(default_factory=list)

    def by_key(self) -> dict[tuple[str, str], ProfileStatement]:
        return {statement.key: statement for statement in self.statements}

    def to_dict(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'source': self.source,
            'notes': self.notes,
            'statement_count': len(self.statements),
            'statements': [statement.to_dict() for statement in self.statements],
        }
