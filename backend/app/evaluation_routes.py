"""Workbench routes for the RQ2 evaluation harness.

These routes live in the main backend, not in ``requirement-reuse-service``:
the generator must not be able to reach the reference profile or the testbed.
The routes only run the harness and serve its result files. The frontend
renders those files and computes nothing itself.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

RUN_ID_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$')


class EvaluationRunRequest(BaseModel):
    """Start a run. Omitted inputs fall back to the committed pilot assets."""

    label: str = 'workbench run'
    parts: list[str] = Field(default_factory=lambda: ['similarity', 'discovery', 'behaviour', 'trace'])
    scope: str = 'delta'
    package: dict[str, Any] | None = None  # RQ2 package exported by the workbench
    rq1_export: dict[str, Any] | None = None  # RQ1 dataset exported by the workbench
    reference: str | None = None  # path relative to the repository root
    testbed: str | None = None
    corpus: str | None = None
    allow_unconfirmed_bindings: bool = False


def evaluation_router(base_dir: Path) -> APIRouter:
    router = APIRouter(prefix='/api/evaluation', tags=['evaluation'])
    harness_dir = base_dir / 'profile-evaluation'
    runs_dir = Path(os.getenv('VPE_EVALUATION_DIR') or base_dir / '.vpe-workspace' / 'evaluations')
    defaults = {
        'generated': 'examples/rq2-exports/rq2-profile-package-example.json',
        'rq1': 'examples/rq1-exports/rq1-rules-example.json',
        'reference': 'examples/rq2-gold',
        'testbed': 'examples/discovery-testbed',
        'corpus': 'examples/requirement-corpus',
    }

    def harness():
        if str(harness_dir) not in sys.path:
            sys.path.insert(0, str(harness_dir))
        try:
            from profile_evaluation import runner  # noqa: PLC0415
        except ImportError as exc:
            raise HTTPException(status_code=503, detail=f'Evaluation harness is not available: {exc}') from exc
        return runner

    def inside_repo(relative: str | None, fallback: str) -> Path:
        path = (base_dir / (relative or fallback)).resolve()
        if base_dir.resolve() not in path.parents and path != base_dir.resolve():
            raise HTTPException(status_code=400, detail=f'Path must stay inside the repository: {relative}')
        return path

    def run_path(run_id: str) -> Path:
        if not RUN_ID_PATTERN.match(run_id):
            raise HTTPException(status_code=400, detail='Invalid run id.')
        return runs_dir / run_id / 'result.json'

    @router.get('/defaults')
    def evaluation_defaults() -> dict[str, Any]:
        return {
            'runs_dir': str(runs_dir),
            'inputs': {name: {'path': path, 'exists': (base_dir / path).exists()} for name, path in defaults.items()},
        }

    @router.get('/runs')
    def list_runs() -> dict[str, Any]:
        runs = []
        for result_path in sorted(runs_dir.glob('*/result.json'), reverse=True):
            try:
                result = json.loads(result_path.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):
                continue
            manifest = result.get('manifest', {})
            runs.append({
                'id': result_path.parent.name,
                'label': manifest.get('label'),
                'created_at': manifest.get('created_at'),
                'parts': manifest.get('parts', []),
                'summary': result.get('summary', {}),
            })
        return {'runs': runs}

    @router.get('/runs/{run_id}')
    def get_run(run_id: str) -> dict[str, Any]:
        path = run_path(run_id)
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f'Evaluation run not found: {run_id}')
        return json.loads(path.read_text(encoding='utf-8'))

    @router.post('/runs')
    def create_run(payload: EvaluationRunRequest) -> dict[str, Any]:
        runner = harness()
        from datetime import datetime, timezone  # noqa: PLC0415

        run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + re.sub(r'[^A-Za-z0-9]+', '-', payload.label).strip('-')[:40]
        run_dir = runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        generated = inside_repo(None, defaults['generated'])
        if payload.package is not None:
            generated = run_dir / 'input-rq2-package.json'
            generated.write_text(json.dumps(payload.package, indent=2), encoding='utf-8')
        rq1 = inside_repo(None, defaults['rq1'])
        if payload.rq1_export is not None:
            rq1 = run_dir / 'input-rq1-export.json'
            rq1.write_text(json.dumps(payload.rq1_export, indent=2), encoding='utf-8')

        config = runner.RunConfig(
            generated=str(generated),
            reference=str(inside_repo(payload.reference, defaults['reference'])),
            rq1=str(rq1),
            corpus=str(inside_repo(payload.corpus, defaults['corpus'])),
            testbed=str(inside_repo(payload.testbed, defaults['testbed'])),
            label=payload.label,
            parts=payload.parts,
            scope=payload.scope,
            allow_unconfirmed_bindings=payload.allow_unconfirmed_bindings,
            cache_dir=str(runs_dir / 'cache'),
        )
        try:
            result = runner.run_evaluation(config)
        except runner.EvaluationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        (run_dir / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
        return {'id': run_id, 'result': result}

    return router
