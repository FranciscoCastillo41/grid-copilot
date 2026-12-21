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
events_used  # evals/src/grid_evals/plan.py
base_params_sha256  # evals/src/grid_evals/plan.py

# torch.nn.Module.forward: torch calls it through Module.__call__.
_.forward  # model/src/grid_model/models/cnn.py

# unittest.TestCase subclasses: unittest.main() discovers them by type, so nothing names them.
ColourMaths  # scripts/test_check_frontend.py
Tokens  # scripts/test_check_frontend.py
Dependencies  # scripts/test_check_frontend.py
InstallCommand  # scripts/test_check_frontend.py
SourceScan  # scripts/test_check_frontend.py
