# RQ2 Evaluation: Implementation Strategy

This document describes how to build the evaluation harness for generated
profiles. It has three parts.

- **Track A, semantic similarity.** How close is one profile to another, term
  by term and constraint by constraint? The comparison is profile to profile:
  any two profiles can be compared, whatever namespace their extension terms
  use.
- **Track B, discovery testing.** Does a catalogue described with the
  generated profile answer the competency questions as well as one described
  with the reference?
- **Trace check.** Can every generated profile element be followed back to
  source material, and is every approved requirement accounted for?

Tracks A and B cover each other's blind spots. Track A penalises a valid
profile that models something differently from the reference. Track B rewards
any profile that works, but says nothing about closeness to expert modelling.
The trace check is independent of both: it needs no reference profile and
audits how the profile was produced. Results are reported side by side, never
merged into one score.

Status: implemented in `profile-evaluation/`, with a command line
(`scripts/evaluate_rq2.py`), backend routes and a workbench Evaluation tab.
The gold assets under `examples/rq2-gold` and `examples/discovery-testbed`
are a **pilot** written with the harness, not expert-authored: numbers from
them show that the harness works, not how good the generator is. The
generator changes listed under [Trace check](#trace-check) are not done. For
the pipeline being evaluated see [profile-generation.md](profile-generation.md);
for the existing RQ1 harness see
[requirement-extraction.md](requirement-extraction.md).

## Decisions taken

| Topic | Decision |
| --- | --- |
| Reference profile | Any profile can be the reference. Extension terms are matched by meaning with the namespace ignored. |
| Embedding provider | Not fixed. An offline matcher is the default; an endpoint can be plugged in. |
| Workbench tab | In scope. It must show all information the harness produces, down to single items. |
| Trace check | In scope, as a third part of the harness. |
| Testbed size | 30 to 50 fact sheets. At least as many held-out questions as development questions (8 today). |

## What the current code implies for the design

These points come from reading the generator and the example outputs. Each one
changes how the harness has to be built.

| Finding | Consequence |
| --- | --- |
| The generated draft holds only the additions over DCAT-AP. The hand-authored template `profiles/templates/construct-dcat-profile.yaml` also lists the base DCAT slots. | Both sides must be reduced to a **delta over `schemas/dcat_ap_base.yaml`** before comparing. Otherwise shared base slots inflate every score. |
| Obligation is stored as `annotations.obligation_level` in generated drafts and as `annotations.requirement_level` in the templates. | The loader must normalise both keys to one field. |
| The generated SHACL uses a small fragment: `sh:targetClass`, `sh:path`, `sh:minCount 1`, `sh:nodeKind sh:IRI`, `sh:severity`. | Constraints can be compared exactly, property by property. No reasoner is needed in the first version. |
| The template attaches `cx:hasAASSubmodel` and `cx:hasIFCEntity` to `cx:SemanticAnchor`. The example draft attaches them to `dcat:Dataset`. | "Same term" and "same placement" must be scored separately. A strict (class, property) match would count identical terms as wrong. |
| The example draft expresses lifecycle phase with `dcat:theme`. The template uses `cx:hasLifecyclePhase` with an enum. | Track A will count this as a miss. Track B decides whether it matters for discovery. This is the reason both tracks are needed. |
| The RQ2 package carries `provenance_mapping` (requirement → profile element → change → evidence). | Misses can be traced to a pipeline stage, and the trace check has a starting point. |
| The 8 competency questions and tasks in `examples/requirement-corpus` are extraction inputs. | Testing discovery on the same questions measures fit, not generalisation. A held-out split is required. |
| No SHACL validator and no embedding client exist in the repo. CI installs `backend/requirements.txt` and `pytest` only. | The harness needs its own requirements file and an offline default so CI stays green without network access. |

## Architecture

The harness is a separate package. The generation service must never import
it or read the gold assets. This keeps the held-out boundary that the RQ1
codebook already declares (`held_out_validation_input`).

```text
profile-evaluation/
  profile_evaluation/
    model.py        canonical profile model (ProfileStatement)
    loaders.py      LinkML and SHACL loaders, delta over the base schema
    matching.py     exact, declared-equivalence, and embedding matching
    embedding.py    Embedder protocol, offline default, vector cache
    similarity.py   Track A metrics and error attribution
    testbed.py      fact sheets, question intents, bindings
    projection.py   fact sheet -> RDF under a given profile
    discovery.py    query compilation, execution, Track B metrics
    behaviour.py    SHACL verdict agreement on shared test records
    trace.py        trace check over RQ1 export, RQ2 package and corpus
    report.py       result file and Markdown report
  requirements.txt  pyshacl, numpy, scipy (rdflib and PyYAML are already pinned)
scripts/evaluate_rq2.py
backend/app/evaluation_routes.py            serves runs to the workbench
frontend/src/components/EvaluationPanel.tsx the Evaluation tab
examples/rq2-gold/            reference profile and its annotations
examples/discovery-testbed/   fact sheets, questions, bindings
tests/test_profile_evaluation_*.py
```

The entry point follows `scripts/evaluate_rq1.py`: a command-line script that
takes inputs by path and writes one result file.

```bash
python scripts/evaluate_rq2.py similarity \
    --generated examples/rq2-exports/rq2-profile-package-example.json \
    --reference examples/rq2-gold \
    --out evaluation/rq2-similarity.json

python scripts/evaluate_rq2.py discovery \
    --generated examples/rq2-exports/rq2-profile-package-example.json \
    --reference examples/rq2-gold \
    --testbed examples/discovery-testbed \
    --out evaluation/rq2-discovery.json

python scripts/evaluate_rq2.py trace \
    --rq1 examples/rq1-exports/rq1-rules-example.json \
    --generated examples/rq2-exports/rq2-profile-package-example.json \
    --corpus examples/requirement-corpus \
    --out evaluation/rq2-trace.json
```

`all` runs every part the given inputs allow. `propose-binding` writes a
draft binding for a generated profile (see Track B). `--scope` chooses what
is compared: `delta` (added or changed over the base, the default), `added`
(new terms only) or `full`. `similarity` also accepts two plain LinkML or
SHACL files, so any two profiles can be compared. The RQ2 package is the preferred input for the generated
side because it holds the provenance needed for error attribution.

## Shared core: the canonical profile model

Profiles are never compared as YAML or Turtle text. Both tracks work on a list
of normalised statements.

```text
ProfileStatement
  target_class    expanded IRI of the base class (dcat:Dataset, ...)
  path            property IRIs from the dataset node, length 1 or more
  property        expanded IRI of the last property in the path
  local_name      property name without namespace, normalised
  origin          standard | extension
  range_kind      literal | iri | class | enum
  range_value     datatype, class IRI, or enum name
  min_count       0 or 1
  max_count       1 or unbounded
  obligation      mandatory | recommended | optional
  value_set       enum values or vocabulary IRI, if any
  text            label, definition or usage note (input for soft matching)
  provenance      requirement ids and change id (generated side only)
```

`origin` is `standard` when the property comes from a shared vocabulary on a
configured list. The default list is the one the generator treats as reusable:
DCAT, DCTERMS, PROV, SKOS and FOAF. Everything else is an `extension`,
whatever its namespace.

Two loaders produce this model:

- `from_linkml` resolves `is_a` inheritance, class `slots`, `slot_usage`,
  `required`, `multivalued`, and both obligation annotation keys. Profile
  classes are mapped to their base class through `profile_of`.
- `from_shacl` reads node shapes and property shapes. Severity maps back to
  obligation with the same table the generator uses.

A profile's LinkML and SHACL should yield the same statements. The harness
checks this for every input and reports disagreements. This is a free
consistency test of the generator and of the reference.

`delta_over_base` then removes every statement that is identical in
`schemas/dcat_ap_base.yaml`. What remains is what the profile adds or
tightens. All Track A scores are computed on this delta.

## Track A: semantic similarity

### Matching

Statements from the two profiles are paired in three passes. Each pass only
sees what the earlier passes left unmatched.

1. **Exact.** For standard terms: the same IRI. For extension terms: the same
   normalised local name, with the namespace ignored. `cx:hasAASSubmodel` and
   `ex:has_aas_submodel` are an exact match.
2. **Declared relation.** A curated file, `term-equivalences.yaml`, lists
   equivalent properties and sub-property links between the vocabularies in
   use. Equivalent terms get full credit. Sub-property links get partial
   credit, set in configuration and reported.
3. **Embedding.** Each remaining term becomes a short text card: label,
   definition or usage note, and range. Cosine similarity is computed for all
   pairs across the two profiles. An optimal one-to-one assignment is solved,
   and pairs above a threshold are kept.

The matching is one-to-one on purpose. It stops a generic term from collecting
credit for several terms on the other side.

Namespaces still matter in one place: whether a need is met by reusing a
standard term or by minting an extension. That is scored as its own metric
below and does not depend on which extension namespace is used.

### Embedding provider

`embedding.py` mirrors the existing LLM layer: a small protocol with
swappable implementations.

- `lexical`, the default: token and character n-gram cosine. Deterministic
  and offline. It is used in CI and reported as a floor in every run.
- `openai-compatible`: any `/embeddings` endpoint, configured by environment
  variables in the same style as `RRS_LLM_*`.

Vectors are cached on disk by model name and text hash. A run can then be
repeated offline and gives identical numbers. The result file records which
embedder was used.

### Metrics

| Metric | Definition | What it shows |
| --- | --- | --- |
| Exact term P / R / F1 | Pass 1 matches over the two deltas | Strict agreement on term choice |
| Soft term P / R / F1 | All three passes, credit equal to the match weight | Agreement on meaning when the name differs |
| Placement accuracy | Share of matched terms attached to the same base class. A second figure also accepts a class one hop away. | Structural agreement, separate from term choice |
| Obligation agreement | Exact agreement on matched terms, plus counts of stricter and looser | Whether the generator over- or under-constrains |
| Cardinality and range agreement | Exact agreement on `min_count`, `max_count`, `range_kind` | Constraint-level correctness |
| Value-set overlap | Jaccard overlap of enum values on matched terms | Controlled-vocabulary agreement |
| Reuse-decision agreement | 2 × 2 table: standard term or extension, one profile against the other | Whether reuse-first behaviour matches the expert |
| Profile size | Number of delta statements on each side | Context for all of the above, and for minimal mode |

### Threshold calibration

The embedding threshold is not chosen by eye. A small labelled file,
`match-calibration.yaml`, holds term pairs marked as same meaning or different
meaning. The threshold is set on that file. Results are reported at the
calibrated value and at one step either side, so a reader can see how
sensitive the soft scores are.

### Error attribution

Each reference element is annotated with the gold requirement and the
competency questions it serves (`element-provenance.yaml`). When a reference
element has no match, the harness walks back through the pipeline and assigns
one cause:

| Cause | Meaning |
| --- | --- |
| `not_extracted` | No extracted requirement matches the gold requirement. An RQ1 miss. |
| `not_approved` | Extracted, but rejected or left unreviewed. |
| `wrong_term` | Approved, but RQ2 selected a different term. |
| `held_for_review` | A change was proposed but excluded as `needs_review` or not accepted. |

Unmatched generated elements are listed for expert adjudication as either a
valid alternative or an error. This table is the main input for the
qualitative discussion.

## Track B: discovery testing

### Testbed assets

**Fact sheets.** Each test dataset is described without any profile
vocabulary. Facts are typed with the `discovery_need_types` from
`rq1_codebook.yaml`.

```yaml
id: ds-017
title: HVAC equipment register, Building X
description: Maintenance register exported from the facility system.
facts:
  - {need: asset_or_entity_scope, key: asset_type, value: hvac_equipment}
  - {need: lifecycle_phase, key: phase, value: operation}
  - {need: semantic_anchor, key: aas_submodel, value: "https://example.org/aas/TechnicalData"}
  - {need: access_and_license, key: license, value: "https://creativecommons.org/licenses/by/4.0/"}
```

The set must include distractors. One example is a dataset whose description
mentions "design" while its lifecycle phase is operation. Without distractors,
keyword search scores as well as structured search and the test shows nothing.

**Questions.** Each competency question gets a profile-neutral intent and a
split label.

```yaml
- id: cq-04
  text: Which datasets reference a specific AAS submodel or semantic ID?
  split: held_out
  intent:
    - {key: aas_submodel, op: equals, param: submodel}
  params:
    - {submodel: "https://example.org/aas/TechnicalData"}
```

The expected answer set is computed directly from the fact sheets by applying
the intent to the facts. No RDF and no profile are involved, so the ground
truth cannot favour any profile.

**Bindings.** A binding says how a profile expresses each fact key: a property
path from the dataset node and a value encoding, or "not expressible".

- For plain DCAT-AP and for the reference, bindings are written by hand.
- For a generated profile, a script proposes the binding from the RQ2
  package: each generated slot points to its source requirements and their
  `requirement_type`. A reviewer confirms each row. The binding is then
  frozen and stored with the run before any query is executed.

The binding step is the main human judgement in Track B. Freezing it before
results exist, and publishing it, is what keeps it honest.

### Pipeline

1. **Project.** Each fact sheet becomes an RDF record under each profile,
   using that profile's binding.
2. **Validate.** Each record is checked against that profile's SHACL. A
   record that fails its own profile is a harness bug or a profile defect,
   and is reported.
3. **Compile queries.** Each intent is compiled to SPARQL from the binding.
   A bound key becomes a triple pattern. An unbound key is handled under two
   regimes, both reported:
   - *strict*: the fact is dropped and the question counts as unanswerable;
   - *realistic*: the fact goes into free text, and the query falls back to
     a keyword filter over title, description and keywords.
4. **Run.** Queries run on an in-memory rdflib graph.
5. **Score.** Returned sets are compared with expected answer sets.

Queries are compiled, not hand-written per profile. Hand-written queries
would let the experimenter tune each profile differently.

### Metrics

| Metric | Definition |
| --- | --- |
| Answerability | Share of questions where every intent key is bound to a structured property |
| Answer-set P / R / F1 | Per question and parameter set, then macro-averaged |
| Normalised discovery gain | (F1 generated − F1 baseline) ÷ (F1 reference − F1 baseline) |
| Task field availability | For assessment tasks that are not retrieval questions: share of the needed facts a record exposes in structured form |
| Profile size | Reported beside every discovery score |

Development questions and held-out questions are always reported separately.
Profile size sits beside the discovery scores because a profile can win
discovery by adding every possible property. That would defeat the purpose of
minimal mode.

## Bridge: SHACL behaviour agreement

Two shape graphs can look different and still accept and reject the same
records. This check measures that directly.

- Take the Track B fact sheets, plus mutants made at fact level: one fact
  removed, or its value kind flipped between literal and IRI.
- Express each record under each profile's own binding, and validate it with
  that profile's own shapes. A profile without a shapes file gets shapes
  built from its canonical statements.
- Report verdict agreement and Cohen's kappa, at violation level and at
  warning level separately. List every disagreement.

Only facts that both profiles can express are mutated. Mutating facts, not
triples, means no property rewriting is needed and nested placements such as
`cx:semanticAnchor` are handled by the bindings.

## Trace check

The trace check audits how a profile was generated. It answers two questions:
is every generated element justified by source material, and was anything
that a reviewer approved dropped without a recorded reason? It needs no
reference profile. Its inputs are the RQ1 export, the RQ2 package and the
source corpus.

### The chain

```text
source artefact -> evidence unit -> requirement -> review decision
    -> profile change -> review decision -> LinkML element -> SHACL property shape
```

### Checks

| Id | Direction | Check |
| --- | --- | --- |
| B1 | Backward | Every slot and class in the draft names a change that exists and was included. |
| B2 | Backward | Every SHACL property shape names a change, with the same requirement ids as that change. |
| B3 | Backward | LinkML and SHACL describe the same elements with the same ids. |
| B4 | Backward | Every change's requirement ids resolve in the RQ1 export, and those requirements are approved. |
| B5 | Backward | Every change's evidence ids resolve, and equal the evidence of its requirements. |
| B6 | Backward | Every evidence unit names an artefact that is in the corpus, and its locator resolves there. |
| B7 | Backward | The id lists written on the element equal the id lists on the change. Nothing is cut. |
| F1 | Forward | Every approved requirement leads to a change, or to a recorded exclusion with a reason code. |
| F2 | Forward | Every change leads to an element, or carries a recorded reason: rejected, held for review, unsupported target class, usage note only. |
| F3 | Forward | In minimal mode, every discovered candidate term that was not selected is kept as an alternative. |
| D1 | Decisions | Every requirement status change has a history entry: who, when, old value, new value. |
| D2 | Decisions | Every change review status has a history entry. |
| D3 | Decisions | The ids in `merged_from` resolve. |
| R1 | Run identity | The package names its requirement set by id and content hash. |
| R2 | Run identity | The RQ1 export names its corpus files by name and hash, and records strategy, extractor, model and prompt version. |
| R3 | Run identity | Replay: generating again from the recorded change set gives the same artefacts. Replaying from the requirement set needs the reviewed set in the package, which is not exported yet. |

B6 needs one resolver per artefact kind. Text evidence is checked verbatim
against the source file. Structured evidence holds derived statements such as
`idShort = Pump_AAS_001` with a locator such as
`$.assetAdministrationShells[0].idShort`, so the resolver follows the locator
and compares the value.

### Metrics and output

| Metric | Definition |
| --- | --- |
| Backward completeness | Share of generated elements whose chain is complete down to a source artefact |
| Forward completeness | Share of approved requirements that end in an element or in a recorded reason |
| Per-check pass rate | Passed items over checked items, for each row above |
| Orphans | Elements with no requirement, requirements with no outcome, evidence with no source |
| Decision coverage | Share of status changes that have a history entry |

The output holds one chain per generated element and one outcome per approved
requirement. Each hop is marked `ok`, `missing` or `mismatch`, with the ids
involved.

### First pass over the committed examples

A manual run of these checks on `examples/rq1-exports` and
`examples/rq2-exports` gives the following. It shows which links already hold
and which the generator does not yet record.

| Check | Result on the examples |
| --- | --- |
| B1, B2 | Pass. 5 of 5 slots and 5 of 5 property shapes name their change. |
| B4, B5 | Ids resolve: 8 of 8 requirement ids and 43 of 43 evidence references (33 distinct units). The approval part of B4 fails, see D1. |
| B6 | All 33 units name an artefact that is in the corpus and carry a locator. The 6 text units are found verbatim. The 27 structured units (AAS JSON, RDF, IFC) need locator resolvers. |
| B7 | Passes on the example, but not guaranteed. `build_slot_definition` keeps only the first 12 evidence ids and 300 characters of rationale. `merge_slot_definition` merges requirement ids but not evidence ids or the second change id. The largest change in the example has exactly 12 evidence ids. |
| F1 | Fails for one requirement. `provenance_mapping` covers 7 of the 8 approved requirements. The eighth belongs to change `pchg-f0fc80d8af` (`dcat:accessURL`), excluded as `needs_review`. The reason appears only in a free-text validation note. |
| D1 | Fails. The RQ1 export lists all 21 requirements as `candidate`, while the package reports 8 approved. The review that approved them is in no committed file. |
| D2 | Fails. The change set has no review history. Five changes are `accepted` with no record of the decision. |
| R1 | Fails. The package's `source_requirement_set_id` is empty, and the RQ1 export has no id or hash. |

The example change set also has no `mode` field, so it predates minimal mode
and should be regenerated before it is used as a fixture.

### Generator changes needed for complete traces

The harness only reports gaps. Closing them means small changes in
`requirement-reuse-service`:

1. Give the RQ1 export a stable id and content hash, and record the name and
   hash of each corpus file. Record both in the RQ2 package.
2. Export the reviewed requirement set with the package, including status and
   history, so approvals are part of the record.
3. Write a history entry when a profile change is accepted, rejected or
   edited.
4. Add `provenance_mapping` rows for approved requirements that produced no
   element, with an `outcome` and a `reason` code.
5. Stop cutting id lists in element annotations, and merge evidence ids and
   change ids when slots are merged.

## Workbench Evaluation tab

The tab shows everything the harness produced, down to single items. To make
that possible there is one rule: **the result file is complete, and the tab
only renders it.** The tab computes nothing, so every number on screen comes
from the same code path as the report.

### Result file contract

One JSON file per run:

| Section | Content |
| --- | --- |
| `manifest` | Harness version, time, input paths and hashes, condition label, embedder, thresholds, configuration |
| `profiles` | Canonical statements for each side, as delta and as full profile |
| `similarity` | All metrics. Every match with its pass, weight, both statements and constraint differences. Every unmatched element, with attribution on the reference side. |
| `discovery` | The bindings used. Per question and profile: SPARQL text, returned ids, expected ids, P / R / F1. Records that fail their own SHACL. |
| `behaviour` | Per record: verdict from each shape graph, and the constraint that fired |
| `trace` | The check table, one chain per element, one outcome per approved requirement |

### Views

1. **Summary.** Headline figures for each track and trace completeness, one
   column per condition.
2. **Similarity.** The two profiles side by side, one row per term, marked as
   exact, soft, unmatched or constraint mismatch. A row opens the full
   statements and the differences.
3. **Discovery.** The question list. A question opens its query for each
   profile, with returned and expected datasets, misses and false hits.
4. **Trace.** A generated element opens its chain: change, requirements,
   evidence, and the source excerpt. Failed hops are marked. The list can be
   filtered by failed check.
5. **Run details.** The manifest.

### Wiring

- `backend/app/evaluation_routes.py` adds `GET /api/evaluation/runs`,
  `GET /api/evaluation/runs/{id}`, `POST /api/evaluation/runs` and
  `GET /api/evaluation/defaults`. Runs are stored under
  `.vpe-workspace/evaluations/`, or `VPE_EVALUATION_DIR` if set. A run can
  take an RQ2 package and an RQ1 export uploaded from the tab; without them
  it uses the committed examples.
- `frontend/src/App.tsx` gets an `evaluation` value in `WorkbenchTab`, shown
  by a new `EvaluationPanel.tsx`.
- The routes live in the main backend, not in `requirement-reuse-service`.
  That container mounts only `requirement-sets`, so the generator cannot
  reach the gold assets.

## Experimental conditions

The harness treats each condition as one input package and produces the same
result file for all of them.

| Condition | Role |
| --- | --- |
| Plain DCAT-AP base | Lower bound |
| Generated: rules, minimal, all changes auto-accepted | Fully automatic baseline |
| Generated: LLM or hybrid, minimal, auto-accepted | Strategy comparison |
| Generated: exploratory mode | Recall ceiling, and its cost in profile size |
| Generated: human-reviewed change set | Value of the review step |
| Reference | Upper bound |

## Gold assets

These need human work and block everything after the first code phase.

| Asset | Location | Notes |
| --- | --- | --- |
| Reference profile (LinkML and SHACL) | `examples/rq2-gold/` | Any profile, in any namespace. SHACL is exported from the LinkML with the editor's existing export, so both sides share one form. |
| Element provenance | `examples/rq2-gold/element-provenance.yaml` | Reference element → gold requirement ids and question ids |
| Term equivalences | `examples/rq2-gold/term-equivalences.yaml` | Small and curated |
| Calibration pairs | `examples/rq2-gold/match-calibration.yaml` | Labelled before any results are seen |
| Fact sheets | `examples/discovery-testbed/fact-sheets/` | 30 to 50, with distractors |
| Questions with intents | `examples/discovery-testbed/questions.yaml` | Development and held-out split, at least 8 held out |
| Hand-written bindings | `examples/discovery-testbed/bindings/` | Baseline and reference |

**Held-out rule.** Gold assets live outside `examples/requirement-corpus`.
The harness refuses to run if the text of a held-out question appears among
the user tasks recorded in the RQ1 export.

## Phases

Each phase ends with something runnable and tested.

| Phase | Deliverable | Done when |
| --- | --- | --- |
| 0. Contracts and gold assets | File formats above, a pilot reference, 10 fact sheets, split questions | Formats are fixed and one end-to-end pilot is possible |
| 1. Core, exact similarity, trace check | `model`, `loaders`, pass 1 matching, exact metrics, `trace`, result file skeleton | The example package scores against the pilot reference, and the trace check reproduces the first-pass table above |
| 2. Soft matching | `embedding`, passes 2 and 3, calibration, error attribution | Soft scores are reproducible offline from the cache |
| 3. Discovery testbed | `testbed`, `projection`, `discovery` | Baseline, generated and reference run through the same compiled queries |
| 4. Behaviour agreement | `behaviour`, mutants | Agreement table produced for matched terms |
| 5. Report and Evaluation tab | `report`, backend routes, `EvaluationPanel`, example results under `examples/` | One command regenerates every table, and the tab shows every item in the result file |

The trace check sits in phase 1 because it needs only files that already
exist. The generator changes for complete traces run beside phase 1, so later
runs produce packages that pass. Phase 0 continues in parallel, since the
full gold set is the long task.

## Testing and CI

- Fixture profiles with known answers: identical profiles score 1.0,
  disjoint profiles score 0, and a profile with one moved term, one renamed
  term and one tightened constraint gives exactly the expected table.
- Namespace fixture: the same profile under two extension namespaces scores
  1.0 on every Track A metric.
- Loader round trip on `examples/rq2-exports`: LinkML and SHACL yield the
  same statements.
- Trace fixtures: one complete package that passes every check, and one
  broken copy per check that fails exactly that check.
- Track B on a three-dataset, two-question fixture with answers worked out by
  hand, including one distractor.
- The lexical embedder is the default, so tests need no network.
- CI adds `profile-evaluation/requirements.txt` to its install step. Tests
  that need pyshacl skip cleanly if it is absent.

## Threats to validity

| Threat | Mitigation |
| --- | --- |
| A single reference encodes one expert's modelling choices | Soft matching, Track B, and expert adjudication of unmatched generated elements. A second reference if resources allow. |
| The generator's term registry and the reference share term names when the reference is the Construct-DCAT template | State it when that template is the reference. Soft scores and Track B do not depend on shared names. |
| Questions used in extraction are also used in testing | Held-out split, reported separately |
| Binding judgement in Track B | Script-proposed, reviewer-confirmed, frozen before queries run, published with results |
| Synthetic catalogue | Fact sheets derived from real artefacts where possible; distractors; limits stated |
| Dependence on the embedder | Cached vectors, recorded embedder, lexical floor, three thresholds |
| Small sample | Per-item tables, bootstrap intervals, no significance claims at pilot size |
| A complete trace is not a correct trace | The trace check proves links exist and resolve. Whether the evidence really supports the requirement stays an expert judgement, sampled and reported. |

## References

Similarity against a reference:

- Dellschaft and Staab, [On How to Perform a Gold Standard Based Evaluation of Ontology Learning](https://www.doi.org/10.1007/11926078_17), ISWC 2006.
- Maedche and Staab, [Measuring Similarity between Ontologies](https://link.springer.com/doi/10.1007/3-540-45810-7_24), EKAW 2002.
- Zavitsanos, Paliouras and Vouros, [Gold Standard Evaluation of Ontology Learning Methods through Ontology Transformation and Alignment](https://doi.org/10.1109/TKDE.2010.195), TKDE 2011.
- Euzenat, [Semantic Precision and Recall for Ontology Alignment Evaluation](https://www.ijcai.org/Abstract/07/054), IJCAI 2007.
- Lo et al., [End-to-End Ontology Learning with Large Language Models](https://arxiv.org/abs/2410.23584), NeurIPS 2024.
- He et al., [BERTMap: A BERT-Based Ontology Alignment System](https://ojs.aaai.org/index.php/AAAI/article/view/20510), AAAI 2022.
- Zhou, Bobet and Acosta, [NL2SHACL-Bench](https://arxiv.org/pdf/2608.07530), arXiv 2026.
- Leinberger et al., [Deciding SHACL Shape Containment through Description Logics Reasoning](https://arxiv.org/abs/2008.13603), ISWC 2020.
- Lippolis et al., [Ontology Generation using Large Language Models](https://arxiv.org/abs/2503.05388), ESWC 2025.
- [CQ4OE: A benchmark for assessing LLM-assisted ontology generation from competency questions](https://arxiv.org/pdf/2609.26029), arXiv 2026.

Discovery and task-based testing:

- Brank, Grobelnik and Mladenić, [A Survey of Ontology Evaluation Techniques](https://aile3.ijs.si/dunja/SiKDD2005/Papers/BrankEvaluationSiKDD2005.pdf), SiKDD 2005.
- Raad and Cruz, [A Survey on Ontology Evaluation Methods](https://www.scitepress.org/Papers/2015/55910/), 2015.
- Wiśniewski et al., [Competency Questions and SPARQL-OWL Queries Dataset and Analysis](https://www.arxiv.org/abs/1811.09529), 2018.
- Keet and Ławrynowicz, [Test-Driven Development of Ontologies](https://arxiv.org/abs/1512.06211), ESWC 2016.
- Fernández-Izquierdo and García-Castro, [Themis](https://github.com/oeg-upm/Themis), ESWC 2019.
- [Pattern-based design applied to cultural heritage knowledge graphs](https://arxiv.org/pdf/1911.07585) (the ArCo project and its TESTaLOD test tool), 2019.
- Chapman et al., [Dataset search: a survey](https://www.arxiv.org/abs/1901.00735), VLDB Journal 2020.
- Lin et al., [ACORDAR: A Test Collection for Ad Hoc Content-Based (RDF) Dataset Retrieval](https://www.github.com/nju-websoft/ACORDAR), SIGIR 2022.
- Neumaier, Umbrich and Polleres, [Automated Quality Assessment of Metadata across Open Data Portals](https://aic.ai.wu.ac.at/~polleres/publications/neum-etal-2016JDIQ.pdf), JDIQ 2016.

The papers were located by search and checked at abstract level. Exact metric
definitions should be read from the full texts before they are cited. No
literature search has been done yet for the trace check; requirements
traceability is the field to look in.
