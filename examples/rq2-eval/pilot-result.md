# RQ2 evaluation report: pilot: rules example vs Construct-DCAT template

Created 2026-12-03T20:09:32+00:00 with harness 0.1.0, embedder `lexical`.

## Track A: semantic similarity

Scope: `delta`. Embedding threshold: 0.4.

| Metric | Precision | Recall | F1 |
| --- | --- | --- | --- |
| Exact term | 0.80 | 0.17 | 0.29 |
| Soft term | 0.80 | 0.17 | 0.29 |

| Metric | Value |
| --- | --- |
| Profile size (generated / reference) | 5 / 23 |
| Matches (exact / declared / embedding) | 4 / 0 / 0 |
| Placement, same class | 0.50 |
| Placement, same class or one hop | 1.00 |
| Obligation agreement | 0.25 |
| Generated stricter / looser | 3 / 0 |
| Min-count agreement | 0.75 |
| Max-count agreement | 0.75 |
| Range-kind agreement | 1.00 |
| Reuse-decision agreement | 1.00 |

### Matched terms

| Generated | Reference | Pass | Weight | Differences |
| --- | --- | --- | --- | --- |
| dcat:keyword | dcat:keyword | exact | 1.00 | obligation, min_count, max_count |
| dcat:theme | dcat:theme | exact | 1.00 | none |
| cx:hasAASSubmodel | cx:hasAASSubmodel | exact | 1.00 | obligation, placement |
| cx:hasIFCEntity | cx:hasIFCEntity | exact | 1.00 | obligation, placement |

### Reference elements with no match

| Element | On class | Cause | Detail |
| --- | --- | --- | --- |
| dcterms:title | dcat:Dataset | wrong_term | Approved, but a different term was selected: dcat:keyword. |
| dcterms:description | dcat:Dataset | wrong_term | Approved, but a different term was selected: dcat:keyword. |
| dcterms:publisher | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| dcterms:issued | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| dcterms:modified | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| dcat:contactPoint | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| dcat:distribution | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| dcat:accessURL | dcat:Distribution | no_gold_link | The reference element is not linked to a gold requirement. |
| dcat:downloadURL | dcat:Distribution | no_gold_link | The reference element is not linked to a gold requirement. |
| dcterms:license | dcat:Distribution | held_for_review | A change was proposed but not accepted. |
| dcterms:rights | dcat:Distribution | held_for_review | A change was proposed but not accepted. |
| cx:semanticAnchor | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| cx:describesAssetType | dcat:Dataset | wrong_term | Approved, but a different term was selected: dcat:theme, cx:hasAASSubmodel, dcat:theme. |
| cx:usesOntology | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| cx:hasLifecyclePhase | dcat:Dataset | wrong_term | Approved, but a different term was selected: dcat:theme, dcat:theme. |
| cx:hasRepresentationType | dcat:Dataset | not_approved | Extracted, but not approved in review. |
| cx:hasGranularityLevel | dcat:Dataset | no_gold_link | The reference element is not linked to a gold requirement. |
| cx:hasDataSourceSystem | dcat:Dataset | wrong_term | Approved, but a different term was selected: dcterms:provenance. |
| cx:alignsWithConcept | cx:SemanticAnchor | no_gold_link | The reference element is not linked to a gold requirement. |

### Generated elements with no match

| Element | On class | Obligation |
| --- | --- | --- |
| dcterms:provenance | dcat:Dataset | optional |

## Track B: discovery testing

10 fact sheets, 17 questions (9 held out).

### Regime: strict

| Split | Profile | Answerability | F1 | Normalised gain |
| --- | --- | --- | --- | --- |
| all | baseline | 0.10 | 0.10 |  |
| all | generated | 0.45 | 0.45 | 0.67 |
| all | reference | 0.62 | 0.62 |  |
| development | baseline | 0.00 | 0.00 |  |
| development | generated | 0.36 | 0.36 | 0.83 |
| development | reference | 0.43 | 0.43 |  |
| held_out | baseline | 0.20 | 0.20 |  |
| held_out | generated | 0.53 | 0.53 | 0.56 |
| held_out | reference | 0.80 | 0.80 |  |

### Regime: realistic

| Split | Profile | Answerability | F1 | Normalised gain |
| --- | --- | --- | --- | --- |
| all | baseline | 0.10 | 0.91 |  |
| all | generated | 0.45 | 0.98 | 0.85 |
| all | reference | 0.62 | 0.99 |  |
| development | baseline | 0.00 | 0.91 |  |
| development | generated | 0.36 | 0.95 | 0.65 |
| development | reference | 0.43 | 0.98 |  |
| held_out | baseline | 0.20 | 0.92 |  |
| held_out | generated | 0.53 | 1.00 | 1.00 |
| held_out | reference | 0.80 | 1.00 |  |

### Per question (strict regime)

| Question | Split | Profile | Structured | P | R | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| cq-01 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-01 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-01 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-01 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-01 | development | reference | no | 0.00 | 0.00 | 0.00 |
| cq-01 | development | reference | no | 0.00 | 0.00 | 0.00 |
| cq-02 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-02 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-02 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-02 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-02 | development | reference | no | 0.00 | 0.00 | 0.00 |
| cq-02 | development | reference | no | 0.00 | 0.00 | 0.00 |
| cq-03 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-03 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-03 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-03 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-03 | development | reference | no | 0.00 | 0.00 | 0.00 |
| cq-03 | development | reference | no | 0.00 | 0.00 | 0.00 |
| cq-04 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-04 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-04 | development | generated | yes | 1.00 | 1.00 | 1.00 |
| cq-04 | development | generated | yes | 1.00 | 1.00 | 1.00 |
| cq-04 | development | reference | yes | 1.00 | 1.00 | 1.00 |
| cq-04 | development | reference | yes | 1.00 | 1.00 | 1.00 |
| cq-05 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-05 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-05 | development | reference | yes | 1.00 | 1.00 | 1.00 |
| cq-06 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-06 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-06 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-06 | development | generated | yes | 1.00 | 1.00 | 1.00 |
| cq-06 | development | generated | yes | 1.00 | 1.00 | 1.00 |
| cq-06 | development | generated | yes | 1.00 | 1.00 | 1.00 |
| cq-06 | development | reference | yes | 1.00 | 1.00 | 1.00 |
| cq-06 | development | reference | yes | 1.00 | 1.00 | 1.00 |
| cq-06 | development | reference | yes | 1.00 | 1.00 | 1.00 |
| cq-07 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-07 | development | baseline | no | 0.00 | 0.00 | 0.00 |
| cq-07 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-07 | development | generated | no | 0.00 | 0.00 | 0.00 |
| cq-07 | development | reference | no | 0.00 | 0.00 | 0.00 |
| cq-07 | development | reference | no | 0.00 | 0.00 | 0.00 |
| ho-01 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-01 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-01 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-01 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-01 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-01 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-02 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-02 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-02 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-02 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-02 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-02 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | baseline | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | baseline | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | baseline | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-03 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-04 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-04 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-04 | held_out | generated | no | 0.00 | 0.00 | 0.00 |
| ho-04 | held_out | generated | no | 0.00 | 0.00 | 0.00 |
| ho-04 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-04 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-05 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-05 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-05 | held_out | generated | no | 0.00 | 0.00 | 0.00 |
| ho-05 | held_out | generated | no | 0.00 | 0.00 | 0.00 |
| ho-05 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-05 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-06 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-06 | held_out | generated | yes | 1.00 | 1.00 | 1.00 |
| ho-06 | held_out | reference | yes | 1.00 | 1.00 | 1.00 |
| ho-07 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-07 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-07 | held_out | generated | no | 0.00 | 0.00 | 0.00 |
| ho-07 | held_out | generated | no | 0.00 | 0.00 | 0.00 |
| ho-07 | held_out | reference | no | 0.00 | 0.00 | 0.00 |
| ho-07 | held_out | reference | no | 0.00 | 0.00 | 0.00 |
| ho-08 | held_out | baseline | no | 0.00 | 0.00 | 0.00 |
| ho-08 | held_out | generated | no | 0.00 | 0.00 | 0.00 |
| ho-08 | held_out | reference | no | 0.00 | 0.00 | 0.00 |

## SHACL behaviour agreement

122 records, including mutants, over keys: aas_submodel, access_url, ifc_entity, phase, publisher, representation, source_system.

| Level | Agreement | Cohen's kappa | Generated rejects | Reference rejects |
| --- | --- | --- | --- | --- |
| Violation | 0.49 | 0.00 | 0 | 62 |
| Warning | 0.38 | -0.01 | 16 | 80 |

## Trace check

| Metric | Value |
| --- | --- |
| Backward completeness | 1.00 |
| Forward completeness | 0.88 |
| Decision coverage | 0.00 |
| Checks passed / failed / not applicable | 8 / 6 / 2 |

| Check | Status | Passed | What it checks | First failure |
| --- | --- | --- | --- | --- |
| B1 | pass | 6 of 6 | Every slot and class in the draft names a change that exists and was included. |  |
| B2 | pass | 5 of 5 | Every SHACL property shape names a change, with the same requirement ids as that change. |  |
| B3 | pass | 5 of 5 | LinkML and SHACL describe the same elements with the same ids. |  |
| B4 | fail | 0 of 7 | Every change's requirement ids resolve in the RQ1 export, and those requirements are approved. | pchg-08fde779ab/req-922afd7b20: requirement status in the RQ1 export is 'candidate', not approved |
| B5 | pass | 5 of 5 | Every change's evidence ids resolve, and equal the evidence of its requirements. |  |
| B6 | pass | 28 of 28 | Every evidence unit names an artefact that is in the corpus, and its locator resolves there. |  |
| B7 | pass | 5 of 5 | The id lists written on the element equal the id lists on the change. | The generator keeps only the first 12 evidence ids on an element, so this fails for larger changes. |
| F1 | fail | 7 of 8 | Every approved requirement leads to a change, or to a recorded exclusion with a reason code. | req-5246550764: no element and no recorded reason in provenance_mapping (pchg-f0fc80d8af is needs_review) |
| F2 | pass | 6 of 6 | Every change leads to an element, or carries a recorded reason. |  |
| F3 | not_applicable | 0 of 0 | In minimal mode, every discovered candidate term that was not selected is kept as an alternative. | change set mode is None; the check applies to minimal mode |
| D1 | fail | 0 of 8 | Every requirement status change has a history entry. | req-5246550764: used as approved, but the RQ1 export records status 'candidate' |
| D2 | fail | 0 of 5 | Every change review status has a history entry. | pchg-08fde779ab: status accepted with no review history entry |
| D3 | not_applicable | 0 of 0 | The ids in merged_from resolve. |  |
| R1 | fail | 1 of 3 | The package names its requirement set by id and content hash. | package: source_requirement_set_id is empty |
| R2 | fail | 1 of 2 | The RQ1 export names its corpus files by name and hash, and records strategy, extractor, model and prompt version. | rq1_export: no corpus file list with hashes is recorded |
| R3 | pass | 2 of 2 | Generating again from the recorded change set gives the same artefacts. | Partial replay: change set to artefacts. Replaying requirement set to change set needs the reviewed requirement set in the package. |
