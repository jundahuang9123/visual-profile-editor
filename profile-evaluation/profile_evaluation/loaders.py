"""Loaders that turn LinkML and SHACL into the canonical profile model."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef
from rdflib.collection import Collection

from .model import (
    OBLIGATION_RANK,
    ROOT_CLASSES,
    CanonicalProfile,
    ProfileStatement,
    compact,
    expand,
)

SH = Namespace('http://www.w3.org/ns/shacl#')
XSD_ANYURI = 'http://www.w3.org/2001/XMLSchema#anyURI'

LITERAL_TYPES = {
    'string', 'integer', 'int', 'float', 'double', 'decimal', 'boolean', 'date',
    'datetime', 'time', 'ncname', 'text', 'langstring',
}
IRI_TYPES = {'anyuri', 'uri', 'uriorcurie', 'curie', 'objectidentifier', 'nodeidentifier'}
SEVERITY_TO_OBLIGATION = {
    str(SH.Violation): 'mandatory',
    str(SH.Warning): 'recommended',
    str(SH.Info): 'optional',
}
OBLIGATION_TO_SEVERITY = {'mandatory': SH.Violation, 'recommended': SH.Warning, 'optional': SH.Info}
PROVENANCE_PATTERN = re.compile(r'requirement\(s\)\s+(?P<reqs>.*?)\s+\(change\s+(?P<change>[\w-]+)\)')


def annotation_value(definition: dict[str, Any] | None, key: str) -> Any:
    """Read ``annotations.<key>`` whether it is stored as ``{value: x}`` or as ``x``."""
    annotations = (definition or {}).get('annotations') or {}
    raw = annotations.get(key)
    if isinstance(raw, dict):
        return raw.get('value')
    return raw


def split_ids(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return [item.strip() for item in str(value).split(',') if item.strip()]


def _obligation(definition: dict[str, Any]) -> str:
    # Generated drafts use ``obligation_level``; hand-authored templates use ``requirement_level``.
    level = annotation_value(definition, 'obligation_level') or annotation_value(definition, 'requirement_level')
    level = str(level).lower() if level else None
    if level in OBLIGATION_RANK:
        return level
    return 'mandatory' if definition.get('required') else 'optional'


def _range(range_name: str | None, schema: dict[str, Any], prefixes: dict[str, str]) -> tuple[str, str | None, list[str]]:
    classes = schema.get('classes') or {}
    enums = schema.get('enums') or {}
    types = schema.get('types') or {}
    name = range_name or schema.get('default_range') or 'string'
    lowered = str(name).lower()
    if name in enums:
        values = list((enums[name].get('permissible_values') or {}).keys())
        return 'enum', name, [str(value) for value in values]
    if name in classes:
        class_def = classes[name] or {}
        return 'class', expand(class_def.get('class_uri') or name, prefixes), []
    if lowered in IRI_TYPES:
        return 'iri', None, []
    if name in types:
        type_uri = expand((types[name] or {}).get('uri'), prefixes)
        return ('iri', None, []) if type_uri == XSD_ANYURI else ('literal', type_uri, [])
    if lowered in LITERAL_TYPES:
        return 'literal', lowered, []
    # An undeclared capitalised range is a class defined in an imported base schema.
    if str(name)[:1].isupper():
        return 'class', str(name), []
    return 'literal', lowered, []


def from_linkml(schema: dict[str, Any], name: str = 'profile', source: str = '') -> CanonicalProfile:
    prefixes = {str(key): str(value) for key, value in (schema.get('prefixes') or {}).items() if isinstance(value, str)}
    default_prefix = schema.get('default_prefix')
    classes: dict[str, Any] = schema.get('classes') or {}
    slots: dict[str, Any] = schema.get('slots') or {}
    profile = CanonicalProfile(name=name, source=source)

    def class_target(class_name: str) -> str:
        definition = classes.get(class_name) or {}
        profile_of = annotation_value(definition, 'profile_of')
        if profile_of:
            return expand(str(profile_of), prefixes) or str(profile_of)
        uri = definition.get('class_uri') or (f'{default_prefix}:{class_name}' if default_prefix else class_name)
        return expand(str(uri), prefixes) or str(uri)

    def slot_definition(class_name: str, slot_name: str) -> dict[str, Any]:
        class_def = classes.get(class_name) or {}
        merged: dict[str, Any] = dict(slots.get(slot_name) or {})
        merged.update((class_def.get('attributes') or {}).get(slot_name) or {})
        usage = (class_def.get('slot_usage') or {}).get(slot_name) or {}
        if usage:
            annotations = {**(merged.get('annotations') or {}), **(usage.get('annotations') or {})}
            merged.update(usage)
            if annotations:
                merged['annotations'] = annotations
        return merged

    declared: list[tuple[str, str, dict[str, Any]]] = []
    for class_name, class_def in classes.items():
        class_def = class_def or {}
        names = list(class_def.get('slots') or []) + list((class_def.get('attributes') or {}).keys())
        for slot_name in dict.fromkeys(names):
            declared.append((class_name, slot_name, slot_definition(class_name, slot_name)))

    # A class reached through an object property of a root class is one hop away from it.
    parents: dict[str, tuple[str, str]] = {}
    for class_name, slot_name, definition in declared:
        range_name = definition.get('range')
        owner = class_target(class_name)
        if range_name in classes and owner in ROOT_CLASSES:
            slot_uri = definition.get('slot_uri') or (f'{default_prefix}:{slot_name}' if default_prefix else slot_name)
            parents.setdefault(class_target(range_name), (owner, expand(str(slot_uri), prefixes) or str(slot_uri)))

    merged_statements: dict[tuple[str, str], ProfileStatement] = {}
    for class_name, slot_name, definition in declared:
        slot_uri = definition.get('slot_uri') or (f'{default_prefix}:{slot_name}' if default_prefix else slot_name)
        property_iri = expand(str(slot_uri), prefixes) or str(slot_uri)
        target = class_target(class_name)
        range_kind, range_value, value_set = _range(definition.get('range'), schema, prefixes)
        obligation = _obligation(definition)
        text_parts = [
            definition.get('title'),
            definition.get('description'),
            annotation_value(definition, 'usage_note'),
            annotation_value(definition, 'rationale'),
        ]
        root_class, path = target, [property_iri]
        if target not in ROOT_CLASSES and target in parents:
            root_class, parent_property = parents[target]
            path = [parent_property, property_iri]
        statement = ProfileStatement(
            target_class=target,
            property=property_iri,
            path=path,
            root_class=root_class,
            range_kind=range_kind,
            range_value=range_value,
            min_count=1 if definition.get('required') else 0,
            max_count=None if definition.get('multivalued') else 1,
            obligation=obligation,
            value_set=value_set,
            label=str(definition.get('title') or slot_name),
            text=' . '.join(str(part) for part in text_parts if part),
            provenance={
                'slot_name': slot_name,
                'class_name': class_name,
                'requirement_ids': split_ids(annotation_value(definition, 'source_requirement_ids')),
                'evidence_ids': split_ids(annotation_value(definition, 'source_evidence_ids')),
                'change_id': annotation_value(definition, 'generated_from_change'),
            },
        )
        existing = merged_statements.get(statement.key)
        if existing is None or OBLIGATION_RANK[statement.obligation] > OBLIGATION_RANK[existing.obligation]:
            merged_statements[statement.key] = statement
    profile.statements = list(merged_statements.values())
    return profile


def _path(graph: Graph, node: Any) -> list[str] | None:
    if isinstance(node, URIRef):
        return [str(node)]
    if isinstance(node, BNode) and (node, RDF.first, None) in graph:
        items = list(Collection(graph, node))
        if items and all(isinstance(item, URIRef) for item in items):
            return [str(item) for item in items]
    return None


def from_shacl(shapes: str | Graph, name: str = 'profile', source: str = '') -> CanonicalProfile:
    graph = shapes if isinstance(shapes, Graph) else Graph().parse(data=shapes, format='turtle')
    profile = CanonicalProfile(name=name, source=source)
    raw: list[tuple[str, Any]] = []
    for shape in set(graph.subjects(SH.targetClass, None)):
        for target in graph.objects(shape, SH.targetClass):
            for property_shape in graph.objects(shape, SH.property):
                raw.append((str(target), property_shape))

    parents: dict[str, tuple[str, str]] = {}
    for target, property_shape in raw:
        path = _path(graph, graph.value(property_shape, SH.path))
        linked = graph.value(property_shape, SH['class'])
        if path and len(path) == 1 and linked is not None and target in ROOT_CLASSES:
            parents.setdefault(str(linked), (target, path[0]))

    merged: dict[tuple[str, str], ProfileStatement] = {}
    for target, property_shape in raw:
        path = _path(graph, graph.value(property_shape, SH.path))
        if not path:
            profile.notes.append(f'Skipped a property shape on {compact(target)} with an unsupported sh:path.')
            continue
        min_count = int(graph.value(property_shape, SH.minCount) or 0)
        max_value = graph.value(property_shape, SH.maxCount)
        severity = graph.value(property_shape, SH.severity)
        if severity is not None and str(severity) in SEVERITY_TO_OBLIGATION:
            obligation = SEVERITY_TO_OBLIGATION[str(severity)]
            if obligation == 'mandatory' and min_count < 1:
                # A violation-level shape without minCount constrains values, not presence.
                obligation = 'optional'
        else:
            obligation = 'mandatory' if min_count >= 1 else 'optional'
        in_list = graph.value(property_shape, SH['in'])
        class_value = graph.value(property_shape, SH['class'])
        datatype = graph.value(property_shape, SH.datatype)
        node_kind = graph.value(property_shape, SH.nodeKind)
        value_set: list[str] = []
        range_value: str | None = None
        if in_list is not None:
            range_kind = 'enum'
            value_set = [str(item) for item in Collection(graph, in_list)]
        elif class_value is not None:
            range_kind, range_value = 'class', str(class_value)
        elif node_kind == SH.IRI or (datatype is not None and str(datatype) == XSD_ANYURI):
            range_kind = 'iri'
        else:
            range_kind, range_value = 'literal', (str(datatype) if datatype is not None else None)
        description = str(graph.value(property_shape, SH.description) or '')
        message = str(graph.value(property_shape, SH.message) or '')
        label = str(graph.value(property_shape, SH.name) or '')
        found = PROVENANCE_PATTERN.search(description)
        root_class, full_path = target, path
        if len(path) == 1 and target not in ROOT_CLASSES and target in parents:
            root_class, parent_property = parents[target]
            full_path = [parent_property, path[0]]
        statement = ProfileStatement(
            target_class=target,
            property=path[-1],
            path=full_path,
            root_class=root_class,
            range_kind=range_kind,
            range_value=range_value,
            min_count=min_count,
            max_count=int(max_value) if max_value is not None else None,
            obligation=obligation,
            value_set=value_set,
            label=label,
            text=' . '.join(part for part in (label, message) if part),
            provenance={
                'requirement_ids': split_ids(found.group('reqs')) if found else [],
                'change_id': found.group('change') if found else None,
                'evidence_ids': [],
            },
        )
        existing = merged.get(statement.key)
        if existing is None or OBLIGATION_RANK[statement.obligation] > OBLIGATION_RANK[existing.obligation]:
            merged[statement.key] = statement
    profile.statements = list(merged.values())
    return profile


def statements_to_shacl(profile: CanonicalProfile) -> Graph:
    """Build a SHACL shapes graph from canonical statements.

    Used when a profile has no shapes file, so both sides of a comparison can
    be validated in the same form.
    """
    graph = Graph()
    graph.bind('sh', SH)
    shapes: dict[str, BNode | URIRef] = {}
    for statement in profile.statements:
        shape = shapes.get(statement.target_class)
        if shape is None:
            shape = URIRef(f'urn:profile-evaluation:shape:{profile.name}:{len(shapes)}')
            shapes[statement.target_class] = shape
            graph.add((shape, RDF.type, SH.NodeShape))
            graph.add((shape, SH.targetClass, URIRef(statement.target_class)))
        node = BNode()
        graph.add((shape, SH.property, node))
        graph.add((node, SH.path, URIRef(statement.property)))
        if statement.obligation == 'mandatory' or statement.min_count >= 1:
            graph.add((node, SH.minCount, Literal(1)))
        if statement.max_count is not None:
            graph.add((node, SH.maxCount, Literal(statement.max_count)))
        if statement.range_kind in {'iri', 'class'}:
            graph.add((node, SH.nodeKind, SH.BlankNodeOrIRI if statement.range_kind == 'class' else SH.IRI))
        if statement.range_kind == 'enum' and statement.value_set:
            Collection(graph, values := BNode(), [Literal(value) for value in statement.value_set])
            graph.add((node, SH['in'], values))
        graph.add((node, SH.severity, OBLIGATION_TO_SEVERITY[statement.obligation]))
    return graph


def delta_over_base(profile: CanonicalProfile, base: CanonicalProfile) -> CanonicalProfile:
    """Keep only what the profile adds to, or changes in, the base schema."""
    base_index = base.by_key()
    delta = CanonicalProfile(name=profile.name, source=profile.source, notes=list(profile.notes))
    for statement in profile.statements:
        base_statement = base_index.get(statement.key)
        if base_statement is None:
            statement.delta_kind = 'added'
        elif (
            statement.obligation != base_statement.obligation
            or statement.min_count != base_statement.min_count
            or statement.range_kind != base_statement.range_kind
        ):
            statement.delta_kind = 'changed'
        else:
            continue
        delta.statements.append(statement)
    return delta


def self_consistency(linkml_profile: CanonicalProfile, shacl_profile: CanonicalProfile) -> dict[str, Any]:
    """A profile's LinkML and SHACL should describe the same elements."""
    linkml_index = {statement.property: statement for statement in linkml_profile.statements}
    shacl_index = {statement.property: statement for statement in shacl_profile.statements}
    only_linkml = sorted(compact(iri) for iri in linkml_index.keys() - shacl_index.keys())
    only_shacl = sorted(compact(iri) for iri in shacl_index.keys() - linkml_index.keys())
    mismatches = []
    for iri in sorted(linkml_index.keys() & shacl_index.keys()):
        left, right = linkml_index[iri], shacl_index[iri]
        differences = {}
        if left.obligation != right.obligation:
            differences['obligation'] = {'linkml': left.obligation, 'shacl': right.obligation}
        if left.min_count != right.min_count:
            differences['min_count'] = {'linkml': left.min_count, 'shacl': right.min_count}
        if (left.range_kind in {'iri', 'class'}) != (right.range_kind in {'iri', 'class'}):
            differences['range_kind'] = {'linkml': left.range_kind, 'shacl': right.range_kind}
        if differences:
            mismatches.append({'property': compact(iri), 'differences': differences})
    shared = len(linkml_index.keys() & shacl_index.keys())
    total = len(linkml_index.keys() | shacl_index.keys())
    return {
        'consistent': not (only_linkml or only_shacl or mismatches),
        'shared_element_count': shared,
        'element_count': total,
        'only_in_linkml': only_linkml,
        'only_in_shacl': only_shacl,
        'constraint_mismatches': mismatches,
    }


@dataclass
class LoadedProfile:
    """A profile as loaded from disk, with every form that was available."""

    name: str
    path: str
    linkml: CanonicalProfile | None = None
    shacl: CanonicalProfile | None = None
    shacl_text: str | None = None
    package: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def primary(self) -> CanonicalProfile:
        """LinkML carries cardinality and ranges, so it wins when both exist."""
        profile = self.linkml or self.shacl
        if profile is None:
            raise ValueError(f'No profile content could be loaded from {self.path}')
        return profile

    def shapes_graph(self) -> Graph:
        if self.shacl_text:
            return Graph().parse(data=self.shacl_text, format='turtle')
        return statements_to_shacl(self.primary)


def load_profile(path: str | Path, name: str | None = None) -> LoadedProfile:
    """Load an RQ2 package, a LinkML file, a SHACL file, or a directory holding them."""
    path = Path(path)
    loaded = LoadedProfile(name=name or path.stem, path=str(path))
    if path.is_dir():
        linkml_files = sorted(path.glob('*.linkml.yaml')) or sorted(path.glob('*profile*.yaml'))
        shape_files = sorted(path.glob('*.ttl'))
        if linkml_files:
            schema = yaml.safe_load(linkml_files[0].read_text(encoding='utf-8'))
            loaded.linkml = from_linkml(schema, loaded.name, str(linkml_files[0]))
        if shape_files:
            loaded.shacl_text = shape_files[0].read_text(encoding='utf-8')
            loaded.shacl = from_shacl(loaded.shacl_text, loaded.name, str(shape_files[0]))
        return loaded
    text = path.read_text(encoding='utf-8')
    if path.suffix == '.json':
        data = json.loads(text)
        draft = data.get('profile_draft_linkml') or data.get('profile_draft')
        if draft:
            loaded.linkml = from_linkml(draft, loaded.name, str(path))
        if data.get('shacl'):
            loaded.shacl_text = data['shacl']
            loaded.shacl = from_shacl(loaded.shacl_text, loaded.name, str(path))
        if 'profile_change_set' in data:
            loaded.package = data
        return loaded
    if path.suffix in {'.ttl', '.turtle'}:
        loaded.shacl_text = text
        loaded.shacl = from_shacl(text, loaded.name, str(path))
        return loaded
    schema = yaml.safe_load(text)
    loaded.linkml = from_linkml(schema, loaded.name, str(path))
    return loaded
