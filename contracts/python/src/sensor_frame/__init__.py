"""Reference consumer of the `sensor_frame.v1` contract (see `contracts/sensor_frame/README.md`)."""

from sensor_frame.contract import CONTRACT_VERSION, SCHEMA_VERSION, is_forbidden_feature_name, role_of
from sensor_frame.load import ContractError, Manifest, SensorFrame, open_split, read_manifest
from sensor_frame.splits import assert_disjoint, time_holdout

__all__ = [
    "CONTRACT_VERSION",
    "SCHEMA_VERSION",
    "ContractError",
    "Manifest",
    "SensorFrame",
    "assert_disjoint",
    "is_forbidden_feature_name",
    "open_split",
    "read_manifest",
    "role_of",
    "time_holdout",
]
