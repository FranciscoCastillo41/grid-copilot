# sensor-frame

Reference consumer of `sensor_frame.v1` and its consumer test. Run with `just check-contracts`.

```python
from pathlib import Path
from sensor_frame import open_split, time_holdout

train = open_split(Path("data/processed/hai/21.03/train1"), "21.03")  # verifies manifest + hashes
fit, validation = time_holdout(train.features(), 0.15, purge_s=60)  # by time; no labels loaded

test = open_split(Path("data/processed/hai/21.03/test1"), "21.03")
labels = test.labels()  # scoring only
```

Tests read the golden fixture in `contracts/fixtures/sensor_frame/`, which the Rust producer test checks byte
for byte against fresh `ingest` output.
