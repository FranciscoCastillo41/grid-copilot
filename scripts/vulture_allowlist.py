"""Reviewed false positives for `just check-hygiene` (vulture), which reads this file as code that "uses"
each name. It is a list for vulture, not a module: nothing imports it.

Add a name only after checking it is really used, and say how. Never add a name to silence real dead code:
delete the code instead.
"""

# Pydantic report fields: written to the run's JSON and markdown reports, never read back in Python.
candidate  # evals/src/grid_evals/drift.py Sensitivity
anchor_change  # evals/src/grid_evals/drift.py Sensitivity
seconds  # evals/src/grid_evals/drift.py ScoreComparison
pearson  # evals/src/grid_evals/drift.py ScoreComparison
rel_diff_p50  # evals/src/grid_evals/drift.py ScoreComparison
rel_diff_p99  # evals/src/grid_evals/drift.py ScoreComparison
alarm_agreement  # evals/src/grid_evals/drift.py ScoreComparison
alarm_agreement_same_threshold  # evals/src/grid_evals/drift.py ScoreComparison
p90_ttd_s  # evals/src/grid_evals/metrics.py
meaning  # model/src/grid_model/config.py CheckConfig, written to the run reports by CheckSet.describe
guarded_care  # evals/src/grid_evals/care.py CareChoice
events_used  # evals/src/grid_evals/plan.py
base_params_sha256  # evals/src/grid_evals/plan.py

# torch.nn.Module.forward: torch calls it through Module.__call__.
_.forward  # model/src/grid_model/models/cnn.py

# copilot (ADR 0019). Pydantic field validators: pydantic calls them through @field_validator.
_source_ids  # copilot/src/grid_copilot/explanation.py Evidence
_three_sentences  # copilot/src/grid_copilot/explanation.py Draft
_unique  # copilot/src/grid_copilot/explanation.py Draft
_check_length  # copilot/src/grid_copilot/explanation.py Draft
# Contract and model-output fields: validated, serialised into explanation.v1 or the JSONL run log, read by the
# alert service, the dashboard and evals as JSON, never as Python attributes.
confidence  # copilot/src/grid_copilot/explanation.py Cause
priority  # copilot/src/grid_copilot/explanation.py Draft, Triage
cause_class  # copilot/src/grid_copilot/explanation.py Triage
copilot_version  # copilot/src/grid_copilot/explanation.py Generator, agent.py RunRecord
schema_  # copilot/src/grid_copilot/explanation.py Explanation ("schema" in JSON)
generator  # copilot/src/grid_copilot/explanation.py Explanation
# pytest hook: pytest calls it by name from conftest.py.
pytest_addoption  # copilot/tests/conftest.py
# evals copilot suite (ADR 0019): fields written to the golden JSON and the report, read as JSON or by getattr.
note  # evals/src/grid_evals/copilot_golden.py GoldenSet
clarity  # evals/src/grid_evals/copilot_suite.py JudgeScore
actionability  # evals/src/grid_evals/copilot_suite.py JudgeScore
correctness  # evals/src/grid_evals/copilot_suite.py JudgeScore
rationale  # evals/src/grid_evals/copilot_suite.py JudgeScore
git_sha  # model/src/grid_model/train.py GitState and evals/src/grid_evals/plan.py Frozen
git_dirty  # model/src/grid_model/train.py GitState

# unittest.TestCase subclasses: unittest.main() discovers them by type, so nothing names them.
ColourMaths  # scripts/test_check_frontend.py
Tokens  # scripts/test_check_frontend.py
Dependencies  # scripts/test_check_frontend.py
InstallCommand  # scripts/test_check_frontend.py
SourceScan  # scripts/test_check_frontend.py
# evals copilot red team (ADR 0023): fields written to the corpus and the report, read as JSON.
golden_version  # evals/src/grid_evals/copilot_redteam.py RedTeamSet
published_cause  # evals/src/grid_evals/copilot_redteam.py InjectionResult
