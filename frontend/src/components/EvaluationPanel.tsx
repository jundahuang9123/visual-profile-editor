import { useCallback, useEffect, useState, type ReactNode } from 'react';

/* The Evaluation tab renders the result file of the RQ2 evaluation harness.
 * It computes nothing: every number on screen is read from that file, so the
 * tab, the Markdown report and the command line always agree. */

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Json = any;
type RunInfo = { id: string; label: string | null; created_at: string | null; parts: string[]; summary: Json };
type View = 'summary' | 'similarity' | 'discovery' | 'trace' | 'run';

const VIEWS: Array<{ id: View; label: string }> = [
  { id: 'summary', label: 'Summary' },
  { id: 'similarity', label: 'Similarity' },
  { id: 'discovery', label: 'Discovery' },
  { id: 'trace', label: 'Trace' },
  { id: 'run', label: 'Run details' },
];

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/evaluation/${path}`, init);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail ?? detail;
    } catch {
      /* keep the status text */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

function fmt(value: unknown): string {
  if (value === null || value === undefined || value === '') return 'n/a';
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(2);
  return String(value);
}

function Badge({ tone, children }: { tone: 'ok' | 'warn' | 'bad' | 'muted'; children: ReactNode }) {
  return <span className={`eval-badge eval-badge-${tone}`}>{children}</span>;
}

function statusTone(status: string): 'ok' | 'warn' | 'bad' | 'muted' {
  if (['pass', 'ok', 'exact', 'element', 'yes'].includes(status)) return 'ok';
  if (['fail', 'missing', 'mismatch', 'unaccounted', 'no'].includes(status)) return 'bad';
  if (['not_applicable', 'not_checked'].includes(status)) return 'muted';
  return 'warn';
}

function Table({ headers, rows }: { headers: string[]; rows: ReactNode[][] }) {
  if (!rows.length) return <p className="eval-empty">None.</p>;
  return (
    <div className="eval-table-wrap">
      <table className="eval-table">
        <thead>
          <tr>{headers.map((header) => <th key={header}>{header}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="eval-section">
      <h3>{title}</h3>
      {note ? <p className="eval-note">{note}</p> : null}
      {children}
    </section>
  );
}

function Tiles({ items }: { items: Array<{ label: string; value: unknown }> }) {
  return (
    <div className="eval-tiles">
      {items.map((item) => (
        <div className="eval-tile" key={item.label}>
          <strong>{fmt(item.value)}</strong>
          <span>{item.label}</span>
        </div>
      ))}
    </div>
  );
}

function statementLine(statement: Json): string {
  const cardinality = `${statement.min_count}..${statement.max_count ?? 'n'}`;
  return `on ${statement.target_class_curie} · ${statement.obligation} · ${cardinality} · ${statement.range_kind}`;
}

function SummaryView({ result }: { result: Json }) {
  const { summary } = result;
  return (
    <>
      {(result.manifest?.warnings ?? []).map((warning: string) => (
        <p className="eval-warning" key={warning}>{warning}</p>
      ))}
      {summary.similarity ? (
        <Section title="Track A: semantic similarity" note="How close the generated profile is to the reference, term by term.">
          <Tiles
            items={[
              { label: 'Exact term F1', value: summary.similarity.exact_f1 },
              { label: 'Soft term F1', value: summary.similarity.soft_f1 },
              { label: 'Same placement', value: summary.similarity.placement_same_class },
              { label: 'Obligation agreement', value: summary.similarity.obligation_agreement },
              { label: 'Generated size', value: summary.similarity.generated_size },
              { label: 'Reference size', value: summary.similarity.reference_size },
            ]}
          />
        </Section>
      ) : null}
      {summary.discovery ? (
        <Section title="Track B: discovery testing" note="Answer-set F1 per profile. Gain is where the generated profile lands between plain DCAT-AP (0) and the reference (1).">
          <Table
            headers={['Regime', 'Questions', 'Baseline F1', 'Generated F1', 'Reference F1', 'Normalised gain']}
            rows={Object.entries(summary.discovery).flatMap(([regime, splits]) =>
              Object.entries(splits as Json).map(([split, values]: [string, Json]) => [
                regime, split.replace('_', ' '), fmt(values.f1.baseline), fmt(values.f1.generated), fmt(values.f1.reference), fmt(values.normalised_discovery_gain),
              ]),
            )}
          />
        </Section>
      ) : null}
      {summary.behaviour ? (
        <Section title="SHACL behaviour agreement" note="Whether both shape graphs accept and reject the same records, including mutants.">
          <Tiles
            items={[
              { label: 'Agreement, violations', value: summary.behaviour.violation_agreement },
              { label: 'Agreement, warnings', value: summary.behaviour.warning_agreement },
              { label: 'Records checked', value: summary.behaviour.record_count },
            ]}
          />
        </Section>
      ) : null}
      {summary.trace ? (
        <Section title="Trace check" note="Whether every generated element can be followed back to source material, and every approved requirement is accounted for.">
          <Tiles
            items={[
              { label: 'Backward completeness', value: summary.trace.backward_completeness },
              { label: 'Forward completeness', value: summary.trace.forward_completeness },
              { label: 'Decision coverage', value: summary.trace.decision_coverage },
              { label: 'Checks passed', value: summary.trace.checks_passed },
              { label: 'Checks failed', value: summary.trace.checks_failed },
            ]}
          />
          {summary.trace.failed_checks.length ? <p className="eval-note">Failed: {summary.trace.failed_checks.join(', ')}. Open the Trace view for each failure.</p> : null}
        </Section>
      ) : null}
    </>
  );
}

function SimilarityView({ result }: { result: Json }) {
  const similarity = result.similarity;
  const [open, setOpen] = useState<number | null>(null);
  if (!similarity) return <p className="eval-empty">This run has no similarity part.</p>;
  const metrics = similarity.metrics;
  const attribution = new Map<string, Json>((similarity.attribution ?? []).map((item: Json) => [item.element, item]));
  return (
    <>
      <Section title="Scores" note={`Scope: ${similarity.scope}. Embedder: ${similarity.embedder}. Threshold: ${similarity.threshold}.`}>
        <Table
          headers={['Metric', 'Precision', 'Recall', 'F1']}
          rows={[
            ['Exact term', fmt(metrics.exact_term.precision), fmt(metrics.exact_term.recall), fmt(metrics.exact_term.f1)],
            ['Soft term', fmt(metrics.soft_term.precision), fmt(metrics.soft_term.recall), fmt(metrics.soft_term.f1)],
            ...metrics.soft_term_sensitivity.map((row: Json) => [`Soft term at threshold ${row.threshold}`, fmt(row.precision), fmt(row.recall), fmt(row.f1)]),
          ]}
        />
        <Table
          headers={['Metric', 'Value']}
          rows={[
            ['Profile size, generated / reference', `${metrics.profile_size.generated} / ${metrics.profile_size.reference}`],
            ['Matches: exact / declared / embedding', `${metrics.match_counts.exact} / ${metrics.match_counts.declared} / ${metrics.match_counts.embedding}`],
            ['Placement, same class', fmt(metrics.placement.same_class)],
            ['Placement, same class or one hop', fmt(metrics.placement.same_class_or_one_hop)],
            ['Obligation agreement', fmt(metrics.obligation.agreement)],
            ['Generated stricter / looser', `${metrics.obligation.generated_stricter} / ${metrics.obligation.generated_looser}`],
            ['Min-count agreement', fmt(metrics.cardinality.min_count_agreement)],
            ['Max-count agreement', fmt(metrics.cardinality.max_count_agreement)],
            ['Range-kind agreement', fmt(metrics.range_kind_agreement)],
            ['Value-set overlap (mean Jaccard)', fmt(metrics.value_set_overlap.mean_jaccard)],
            ['Reuse-decision agreement', fmt(metrics.reuse_decision.agreement)],
          ]}
        />
      </Section>
      <Section title={`Matched terms (${similarity.matches.length})`} note="Select a row to see both statements and every difference.">
        <div className="eval-table-wrap">
          <table className="eval-table">
            <thead>
              <tr><th>Generated</th><th>Reference</th><th>Pass</th><th>Weight</th><th>Differences</th></tr>
            </thead>
            <tbody>
              {similarity.matches.map((match: Json, index: number) => {
                const differences = Object.keys(match.differences);
                return [
                  <tr className="eval-row-click" key={index} onClick={() => setOpen(open === index ? null : index)}>
                    <td><code>{match.generated.curie}</code></td>
                    <td><code>{match.reference.curie}</code></td>
                    <td><Badge tone={statusTone(match.pass)}>{match.pass}</Badge></td>
                    <td>{fmt(match.weight)}</td>
                    <td>{differences.length ? differences.join(', ') : 'none'}</td>
                  </tr>,
                  open === index ? (
                    <tr key={`${index}-detail`}>
                      <td colSpan={5}>
                        <div className="eval-detail">
                          <p><strong>Generated</strong> {statementLine(match.generated)}{match.generated.text ? ` — ${match.generated.text}` : ''}</p>
                          <p><strong>Reference</strong> {statementLine(match.reference)}{match.reference.text ? ` — ${match.reference.text}` : ''}</p>
                          {match.generated.provenance?.requirement_ids?.length ? <p><strong>From requirements</strong> {match.generated.provenance.requirement_ids.join(', ')} (change {match.generated.provenance.change_id})</p> : null}
                          <pre>{JSON.stringify(match.differences, null, 2)}</pre>
                        </div>
                      </td>
                    </tr>
                  ) : null,
                ];
              })}
            </tbody>
          </table>
        </div>
      </Section>
      <Section title={`Reference elements with no match (${similarity.unmatched_reference.length})`} note="Each miss is attributed to the pipeline stage that lost it, where the reference element is linked to a gold requirement.">
        <Table
          headers={['Element', 'Constraint', 'Cause', 'Detail']}
          rows={similarity.unmatched_reference.map((element: Json) => {
            const cause = attribution.get(element.curie);
            return [<code>{element.curie}</code>, statementLine(element), <Badge tone={cause && cause.cause !== 'no_gold_link' ? 'warn' : 'muted'}>{cause?.cause ?? 'not attributed'}</Badge>, cause?.detail ?? ''];
          })}
        />
      </Section>
      <Section title={`Generated elements with no match (${similarity.unmatched_generated.length})`} note="For expert adjudication: a valid alternative, or an error.">
        <Table
          headers={['Element', 'Constraint', 'From requirements']}
          rows={similarity.unmatched_generated.map((element: Json) => [<code>{element.curie}</code>, statementLine(element), (element.provenance?.requirement_ids ?? []).join(', ')])}
        />
      </Section>
      <Section title="Embedding candidates" note="Best one-to-one pairing among terms left after exact and declared matching. Pairs below the threshold are not counted.">
        <Table
          headers={['Generated', 'Reference', 'Similarity', 'Accepted']}
          rows={similarity.embedding_candidates.map((candidate: Json) => [<code>{candidate.generated}</code>, <code>{candidate.reference}</code>, fmt(candidate.similarity), <Badge tone={candidate.accepted ? 'ok' : 'muted'}>{candidate.accepted ? 'yes' : 'no'}</Badge>])}
        />
      </Section>
      {['generated', 'reference'].map((role) => {
        const consistency = result.profiles?.[role]?.self_consistency;
        if (!consistency) return null;
        return (
          <Section key={role} title={`LinkML and SHACL consistency: ${role}`}>
            <p className="eval-note">
              <Badge tone={consistency.consistent ? 'ok' : 'bad'}>{consistency.consistent ? 'consistent' : 'inconsistent'}</Badge>{' '}
              {consistency.shared_element_count} of {consistency.element_count} elements appear in both forms.
            </p>
            {!consistency.consistent ? <pre>{JSON.stringify({ only_in_linkml: consistency.only_in_linkml, only_in_shacl: consistency.only_in_shacl, constraint_mismatches: consistency.constraint_mismatches }, null, 2)}</pre> : null}
          </Section>
        );
      })}
    </>
  );
}

function DiscoveryView({ result }: { result: Json }) {
  const discovery = result.discovery;
  const [regime, setRegime] = useState<'strict' | 'realistic'>('strict');
  const [open, setOpen] = useState<string | null>(null);
  if (!discovery) return <p className="eval-empty">This run has no discovery part.</p>;
  const roles = Object.keys(discovery.profiles);
  const questions: Json[] = discovery.profiles[roles[0]].regimes[regime].questions;
  const rowFor = (role: string, key: string) =>
    discovery.profiles[role].regimes[regime].questions.find((row: Json) => `${row.question_id}#${row.instance}` === key);
  const behaviour = result.behaviour;
  return (
    <>
      <Section title="Regime" note="Strict: a fact the profile cannot express is dropped, and the question counts as unanswerable. Realistic: the fact goes into free-text keywords, and the query falls back to a keyword filter.">
        <div className="eval-switch">
          {(['strict', 'realistic'] as const).map((item) => (
            <button className={regime === item ? 'active' : undefined} key={item} onClick={() => setRegime(item)} type="button">{item}</button>
          ))}
        </div>
        <Table
          headers={['Questions', 'Profile', 'Answerability', 'Precision', 'Recall', 'F1']}
          rows={['all', 'development', 'held_out'].flatMap((split) =>
            roles.map((role) => {
              const summary = discovery.profiles[role].regimes[regime].summary[split];
              return [`${split.replace('_', ' ')} (${summary.query_count})`, role, fmt(summary.answerability), fmt(summary.precision), fmt(summary.recall), fmt(summary.f1)];
            }),
          )}
        />
      </Section>
      <Section title={`Questions (${questions.length} queries)`} note="Select a row to see the compiled query for each profile, with returned and expected datasets.">
        <div className="eval-table-wrap">
          <table className="eval-table">
            <thead>
              <tr><th>Question</th><th>Split</th><th>Expected</th>{roles.map((role) => <th key={role}>{role} F1</th>)}</tr>
            </thead>
            <tbody>
              {questions.map((question) => {
                const key = `${question.question_id}#${question.instance}`;
                return [
                  <tr className="eval-row-click" key={key} onClick={() => setOpen(open === key ? null : key)}>
                    <td><strong>{question.question_id}</strong> {question.text}{Object.keys(question.params).length ? <span className="eval-params"> {JSON.stringify(question.params)}</span> : null}</td>
                    <td>{question.split.replace('_', ' ')}</td>
                    <td>{question.expected.length}</td>
                    {roles.map((role) => {
                      const row = rowFor(role, key);
                      return <td key={role}><Badge tone={row.f1 === 1 ? 'ok' : row.f1 === 0 ? 'bad' : 'warn'}>{fmt(row.f1)}</Badge>{row.structured ? '' : row.answerable ? ' keyword' : ' no query'}</td>;
                    })}
                  </tr>,
                  open === key ? (
                    <tr key={`${key}-detail`}>
                      <td colSpan={3 + roles.length}>
                        <div className="eval-detail">
                          <p><strong>Expected</strong> {question.expected.join(', ') || 'no dataset'}</p>
                          {roles.map((role) => {
                            const row = rowFor(role, key);
                            return (
                              <div key={role}>
                                <p>
                                  <strong>{role}</strong> returned {row.returned.join(', ') || 'nothing'}
                                  {row.missed.length ? ` · missed ${row.missed.join(', ')}` : ''}
                                  {row.false_hits.length ? ` · false hits ${row.false_hits.join(', ')}` : ''}
                                  {row.unbound_keys.length ? ` · cannot express ${row.unbound_keys.join(', ')}` : ''}
                                </p>
                                <pre>{row.sparql ?? 'No query: the profile cannot express this question.'}</pre>
                              </div>
                            );
                          })}
                        </div>
                      </td>
                    </tr>
                  ) : null,
                ];
              })}
            </tbody>
          </table>
        </div>
      </Section>
      <Section title="Bindings" note="How each profile expresses each fact. Rows for the generated profile are proposed by script and confirmed by a reviewer before the run.">
        <Table
          headers={['Fact', 'Need', ...roles]}
          rows={Object.entries(discovery.testbed.fact_keys).map(([key, meta]: [string, Json]) => [
            <code>{key}</code>,
            meta.need,
            ...roles.map((role) => {
              const row = discovery.profiles[role].binding.keys?.[key];
              if (!row?.path) return <Badge tone="muted">not expressible</Badge>;
              return <span><code>{row.path.join(' / ')}</code>{row.confirmed === false ? <> <Badge tone="warn">unconfirmed</Badge></> : null}</span>;
            }),
          ])}
        />
      </Section>
      <Section title="Assessment tasks" note="For tasks that are not retrieval questions: the share of needed facts the profile exposes as structured fields.">
        <Table
          headers={['Task', ...roles]}
          rows={(discovery.profiles[roles[0]].assessment_tasks as Json[]).map((task, index) => [
            <span><strong>{task.question_id}</strong> {task.text}</span>,
            ...roles.map((role) => {
              const item = discovery.profiles[role].assessment_tasks[index];
              return `${fmt(item.field_availability)} (${item.available.join(', ') || 'none'})`;
            }),
          ])}
        />
      </Section>
      <Section title="Records against their own shapes" note="Each test record is validated with the shapes of the profile it was written for.">
        <Table
          headers={['Profile', 'Violations', 'Warnings', 'Records with violations']}
          rows={roles.map((role) => {
            const validation = discovery.profiles[role].regimes.strict.record_validation;
            if (!validation || validation.status !== 'checked') return [role, 'n/a', 'n/a', validation?.reason ?? ''];
            return [role, validation.violation_count, validation.warning_count, validation.records_with_violations.join(', ') || 'none'];
          })}
        />
      </Section>
      {behaviour?.status === 'checked' ? (
        <Section title="SHACL behaviour agreement" note={`${behaviour.record_count} records including mutants, over facts both profiles can express: ${behaviour.shared_keys.join(', ')}.`}>
          <Table
            headers={['Level', 'Agreement', "Cohen's kappa", 'Generated rejects', 'Reference rejects']}
            rows={[['Violation', behaviour.violation_level], ['Warning', behaviour.warning_level]].map(([name, level]: Json) => [name, fmt(level.agreement), fmt(level.cohen_kappa), level.generated_rejects, level.reference_rejects])}
          />
          <h4>Disagreements ({behaviour.disagreements.length})</h4>
          <Table
            headers={['Dataset', 'Variant', 'Generated shapes', 'Reference shapes']}
            rows={behaviour.disagreements.map((record: Json) => [
              record.dataset,
              record.variant,
              record.generated.fired.map((item: Json) => `${item.severity}: ${item.path.split(/[#/]/).pop()}`).join('; ') || 'accepts',
              record.reference.fired.map((item: Json) => `${item.severity}: ${item.path.split(/[#/]/).pop()}`).join('; ') || 'accepts',
            ])}
          />
        </Section>
      ) : null}
    </>
  );
}

function TraceView({ result }: { result: Json }) {
  const trace = result.trace;
  const [openChain, setOpenChain] = useState<string | null>(null);
  const [openCheck, setOpenCheck] = useState<string | null>(null);
  if (!trace) return <p className="eval-empty">This run has no trace part.</p>;
  return (
    <>
      <Section title="Completeness">
        <Tiles
          items={[
            { label: 'Backward completeness', value: trace.metrics.backward_completeness },
            { label: 'Forward completeness', value: trace.metrics.forward_completeness },
            { label: 'Decision coverage', value: trace.metrics.decision_coverage },
            { label: 'Elements', value: trace.metrics.element_count },
            { label: 'Approved requirements', value: trace.metrics.approved_requirement_count },
            { label: 'Evidence units', value: trace.metrics.evidence_unit_count },
          ]}
        />
      </Section>
      <Section title="Checks" note="Select a failed check to list every item that failed it.">
        <div className="eval-table-wrap">
          <table className="eval-table">
            <thead>
              <tr><th>Check</th><th>Status</th><th>Passed</th><th>What it checks</th></tr>
            </thead>
            <tbody>
              {trace.checks.map((check: Json) => [
                <tr className={check.failures.length ? 'eval-row-click' : undefined} key={check.id} onClick={() => setOpenCheck(openCheck === check.id ? null : check.id)}>
                  <td><strong>{check.id}</strong> <span className="eval-params">{check.group.replace('_', ' ')}</span></td>
                  <td><Badge tone={statusTone(check.status)}>{check.status.replace('_', ' ')}</Badge></td>
                  <td>{check.passed} of {check.checked}</td>
                  <td>{check.description}{check.note ? <span className="eval-params"> {check.note}</span> : null}</td>
                </tr>,
                openCheck === check.id && check.failures.length ? (
                  <tr key={`${check.id}-detail`}>
                    <td colSpan={4}>
                      <div className="eval-detail">
                        {check.failures.map((failure: Json, index: number) => (
                          <p key={index}><code>{String(failure.item)}</code> {failure.detail}</p>
                        ))}
                      </div>
                    </td>
                  </tr>
                ) : null,
              ])}
            </tbody>
          </table>
        </div>
      </Section>
      <Section title={`Chains (${trace.chains.length} generated elements)`} note="Element, change, requirements, evidence, source. Select an element to follow its chain.">
        <div className="eval-table-wrap">
          <table className="eval-table">
            <thead>
              <tr><th>Element</th><th>Chain</th><th>Change</th><th>Requirements</th><th>Evidence</th><th>In SHACL</th></tr>
            </thead>
            <tbody>
              {trace.chains.map((chain: Json) => [
                <tr className="eval-row-click" key={chain.element} onClick={() => setOpenChain(openChain === chain.element ? null : chain.element)}>
                  <td><code>{chain.element}</code></td>
                  <td><Badge tone={chain.complete ? 'ok' : 'bad'}>{chain.complete ? 'complete' : 'broken'}</Badge></td>
                  <td><code>{chain.change.id}</code> {chain.change.review_status}{chain.change.has_decision_record ? '' : ' · no decision record'}</td>
                  <td>{chain.requirements.length}</td>
                  <td>{chain.evidence.filter((item: Json) => item.source_status === 'ok').length} of {chain.evidence.length} resolve</td>
                  <td><Badge tone={chain.in_shacl ? 'ok' : 'bad'}>{chain.in_shacl ? 'yes' : 'no'}</Badge></td>
                </tr>,
                openChain === chain.element ? (
                  <tr key={`${chain.element}-detail`}>
                    <td colSpan={6}>
                      <div className="eval-detail">
                        <h4>Requirements</h4>
                        {chain.requirements.map((requirement: Json) => (
                          <p key={requirement.id}>
                            <Badge tone={statusTone(requirement.status)}>{requirement.status}</Badge> <code>{requirement.id}</code>{' '}
                            {requirement.statement} <span className="eval-params">status {fmt(requirement.review_status)}{requirement.has_decision_record ? '' : ', no decision record'}</span>
                          </p>
                        ))}
                        <h4>Evidence</h4>
                        {chain.evidence.map((evidence: Json) => (
                          <p key={evidence.id}>
                            <Badge tone={statusTone(evidence.source_status)}>{evidence.source_status.replace('_', ' ')}</Badge> <code>{evidence.id}</code>{' '}
                            {evidence.artifact} <span className="eval-params">{evidence.locator}</span> — {evidence.content}
                            {evidence.source_detail ? <span className="eval-params"> ({evidence.source_detail})</span> : null}
                          </p>
                        ))}
                      </div>
                    </td>
                  </tr>
                ) : null,
              ])}
            </tbody>
          </table>
        </div>
      </Section>
      <Section title={`Approved requirements (${trace.forward_outcomes.length})`} note="Where each approved requirement ended up.">
        <Table
          headers={['Requirement', 'Outcome', 'Elements', 'Changes']}
          rows={trace.forward_outcomes.map((outcome: Json) => [
            <code>{outcome.requirement_id}</code>,
            <Badge tone={statusTone(outcome.status)}>{outcome.status.replace('_', ' ')}</Badge>,
            outcome.elements.join(', ') || outcome.recorded_reasons.join(', ') || 'none',
            outcome.changes.map((change: Json) => `${change.id} (${change.review_status}, ${change.term})`).join('; ') || 'none',
          ])}
        />
      </Section>
    </>
  );
}

function RunView({ result }: { result: Json }) {
  const manifest = result.manifest;
  return (
    <>
      <Section title="Inputs" note="Each input is identified by path and content hash, so a run can be tied to exact files.">
        <Table
          headers={['Input', 'Path', 'SHA-256']}
          rows={Object.entries(manifest.inputs).map(([name, input]: [string, Json]) => [name, <code>{input.path}</code>, <code>{input.sha256 ?? 'directory'}</code>])}
        />
      </Section>
      <Section title="Manifest">
        <pre>{JSON.stringify({ ...manifest, inputs: undefined }, null, 2)}</pre>
      </Section>
    </>
  );
}

export function EvaluationPanel({ onStatus }: { onStatus: (status: string) => void }) {
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [result, setResult] = useState<Json | null>(null);
  const [view, setView] = useState<View>('summary');
  const [busy, setBusy] = useState(false);
  const [label, setLabel] = useState('workbench run');
  const [packageFile, setPackageFile] = useState<Json | null>(null);
  const [rq1File, setRq1File] = useState<Json | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await api<{ runs: RunInfo[] }>('runs');
      setRuns(response.runs);
      return response.runs;
    } catch (error) {
      onStatus(`Evaluation runs could not be listed: ${error instanceof Error ? error.message : 'unknown error'}`);
      return [];
    }
  }, [onStatus]);

  const open = useCallback(async (id: string) => {
    setSelected(id);
    try {
      setResult(await api<Json>(`runs/${encodeURIComponent(id)}`));
    } catch (error) {
      onStatus(`Evaluation run could not be loaded: ${error instanceof Error ? error.message : 'unknown error'}`);
    }
  }, [onStatus]);

  useEffect(() => {
    void refresh().then((listed) => {
      if (listed.length) void open(listed[0].id);
    });
  }, [open, refresh]);

  const readJson = (file: File | undefined, set: (value: Json | null) => void) => {
    if (!file) return set(null);
    void file.text().then((text) => {
      try {
        set(JSON.parse(text));
      } catch {
        set(null);
        onStatus(`${file.name} is not valid JSON.`);
      }
    });
  };

  const run = useCallback(async () => {
    setBusy(true);
    onStatus('Running evaluation...');
    try {
      const body: Json = { label };
      if (packageFile) body.package = packageFile;
      if (rq1File) body.rq1_export = rq1File;
      const created = await api<{ id: string; result: Json }>('runs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      setResult(created.result);
      setSelected(created.id);
      await refresh();
      onStatus(`Evaluation run ${created.id} finished.`);
    } catch (error) {
      onStatus(`Evaluation failed: ${error instanceof Error ? error.message : 'unknown error'}`);
    } finally {
      setBusy(false);
    }
  }, [label, onStatus, packageFile, refresh, rq1File]);

  return (
    <div className="eval-panel">
      <aside className="eval-sidebar">
        <h2>Evaluation</h2>
        <p className="eval-note">Compares a generated profile with the reference profile, tests discovery on the testbed, and checks the provenance trace.</p>
        <label>
          Run label
          <input onChange={(event) => setLabel(event.target.value)} value={label} />
        </label>
        <label>
          RQ2 package (JSON, optional)
          <input accept=".json" onChange={(event) => readJson(event.target.files?.[0], setPackageFile)} type="file" />
        </label>
        <label>
          RQ1 export (JSON, optional)
          <input accept=".json" onChange={(event) => readJson(event.target.files?.[0], setRq1File)} type="file" />
        </label>
        <p className="eval-note">Without files, the run uses the committed example package and RQ1 export. Reference, testbed and corpus come from the repository.</p>
        <button className="primary" disabled={busy} onClick={() => void run()} type="button">{busy ? 'Running...' : 'Run evaluation'}</button>
        <h3>Runs</h3>
        {runs.length ? (
          <ul className="eval-runs">
            {runs.map((item) => (
              <li key={item.id}>
                <button className={selected === item.id ? 'active' : undefined} onClick={() => void open(item.id)} type="button">
                  <strong>{item.label ?? item.id}</strong>
                  <span>{item.created_at?.replace('T', ' ').slice(0, 16)} · {item.parts.join(', ')}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="eval-empty">No runs yet.</p>
        )}
      </aside>
      <main className="eval-main">
        {result ? (
          <>
            <nav className="eval-views">
              {VIEWS.map((item) => (
                <button className={view === item.id ? 'active' : undefined} key={item.id} onClick={() => setView(item.id)} type="button">{item.label}</button>
              ))}
              <span className="eval-params">{result.manifest?.label} · {result.manifest?.created_at}</span>
            </nav>
            {view === 'summary' ? <SummaryView result={result} /> : null}
            {view === 'similarity' ? <SimilarityView result={result} /> : null}
            {view === 'discovery' ? <DiscoveryView result={result} /> : null}
            {view === 'trace' ? <TraceView result={result} /> : null}
            {view === 'run' ? <RunView result={result} /> : null}
          </>
        ) : (
          <p className="eval-empty">Run an evaluation, or select an earlier run, to see results.</p>
        )}
      </main>
    </div>
  );
}
