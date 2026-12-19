"""The rules of `sensor_frame.v1`, as constants. `tests/test_spec.py` checks them against
`contracts/sensor_frame/columns.json`, so this module and the JSON document cannot drift apart."""

from typing import Final, Literal

CONTRACT_VERSION: Final = "1.0.0"
SCHEMA_VERSION: Final = "sensor_frame.v1"

TIMESTAMP: Final = "timestamp"
STEP_MS: Final = 1000

FEATURES_DIR: Final = "features"
LABELS_DIR: Final = "labels"

# A feature column may never carry one of these names (case ignored), so the answer cannot reach a model.
FORBIDDEN_FEATURE_EXACT: Final = frozenset({"label", "time", "timestamp"})
FORBIDDEN_FEATURE_PREFIXES: Final = ("attack",)

LABEL_VALUES: Final = frozenset({0, 1})

Role = Literal["train", "test"]


# ASCII-only lower-casing, as in ingest (`to_ascii_lowercase`) and the JSON Schema ([Aa] classes).
_ASCII_LOWER: Final = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def is_forbidden_feature_name(name: str) -> bool:
    """True if `name` looks like a label or time column and so must not be a feature."""
    lower = name.strip().translate(_ASCII_LOWER)
    return lower in FORBIDDEN_FEATURE_EXACT or lower.startswith(FORBIDDEN_FEATURE_PREFIXES)


def role_of(split: str) -> Role:
    """The role of a split from its name: `train*` is normal operation, `test*` carries attack labels."""
    if split.startswith("train"):
        return "train"
    if split.startswith("test"):
        return "test"
    raise ValueError(f"split {split!r} is neither train* nor test*")
