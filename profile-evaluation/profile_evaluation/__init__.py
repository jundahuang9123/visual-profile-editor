"""RQ2 evaluation harness: profile similarity, discovery testing, and trace check.

This package is deliberately separate from ``requirement-reuse-service``. The
generation service must never import it or read the gold assets it uses.
See ``docs/profile-evaluation.md`` for the design.
"""

HARNESS_VERSION = '0.1.0'
RESULT_SCHEMA_VERSION = 'rq2-evaluation-result-v1'
