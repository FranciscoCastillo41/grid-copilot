"""ADR 0016: the physics-informed graph forecaster, on the small synthetic plant of the layer tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from test_layers import TAGS, FloatArray, fit_split, plant

from grid_model.config import GraphConfig, PhysicsPair, load_config
from grid_model.models.graph import GraphDetector, build_graph, complete_window_ends, relation_name

REPO = Path(__file__).resolve().parents[2]
VALVE = PhysicsPair(target="P1_FCV01Z", inputs=["P1_FCV01D"])


def graph_config(**overrides: object) -> GraphConfig:
    base: dict[str, object] = {
        "kind": "graph",
        "window": 8,
        "hidden": 8,
        "rounds": 2,
        "epochs": 3,
        "batch_size": 64,
        "learning_rate": 0.01,
        "train_stride": 4,
        "patience": 2,
        "threads": 1,
        "lags": [0, 1, 2, 3, 5],
        "pairs": [VALVE.model_dump(), {"target": "P1_FT01", "inputs": ["P1_FCV01Z"]}],
        "balance_lags": [1, 2],
        "balances": [{"target": "P1_LIT01", "inputs": ["P1_LIT01", "P1_FT01"]}],  # LIT01 absent: skipped
        "devices": {"FCV01": ["P1_FCV01D", "P1_FCV01Z"], "FT01": ["P1_FT01"], "PP01": ["P1_PP01D"]},
        "links": [("FCV01", "TK01"), ("TK01", "FT01")],
        "hub_links": [("P1", "P4"), ("P2", "P4")],
    }
    base.update(overrides)
    return GraphConfig.model_validate(base)


def fitted(seed: int = 7) -> GraphDetector:
    d = GraphDetector(graph_config(), seed, TAGS)
    fit, val = fit_split(3000)
    d.fit(fit, val)
    return d


@pytest.fixture(scope="module")
def detector() -> GraphDetector:
    return fitted()


# --- graph -----------------------------------------------------------------------------------------------


def test_graph_has_exactly_the_declared_edges() -> None:
    g = build_graph(TAGS, [VALVE], graph_config())
    physics = relation_name(VALVE)
    assert g.nodes[: g.observed] == [*TAGS, physics]
    assert g.process == ["P1", "P1", "P1", "P2", "P2", "P2", "P1"]
    i = {n: k for k, n in enumerate(g.nodes)}
    edges = {
        frozenset((g.nodes[a], g.nodes[b])) for a, b in zip(*np.nonzero(g.adjacency), strict=True) if a != b
    }
    expected = {
        frozenset(e)
        for e in [
            ("P1_FCV01D", "device:FCV01"),
            ("P1_FCV01Z", "device:FCV01"),
            ("P1_FT01", "device:FT01"),
            ("device:FCV01", "device:TK01"),
            ("device:TK01", "device:FT01"),
            (physics, "P1_FCV01Z"),
            (physics, "P1_FCV01D"),
            *((t, "hub:P1") for t in ["P1_FCV01D", "P1_FCV01Z", "P1_FT01", physics]),
            *((t, "hub:P2") for t in ["P2_A", "P2_B", "P2_C"]),
            ("hub:P1", "hub:P4"),
            ("hub:P2", "hub:P4"),
        ]
    }
    assert edges == expected
    assert (g.adjacency == g.adjacency.T).all()
    assert g.adjacency.diagonal().all()
    assert "device:PP01" in i  # its tag is absent: kept as a hidden node, no edge to a tag
    assert g.device_tags_absent == ["P1_PP01D"]
    assert not g.adjacency[i["device:PP01"]].sum() - 1


def test_turbine_reaches_boiler_only_through_hubs() -> None:
    g = build_graph(TAGS, [VALVE], graph_config())
    a = g.adjacency.astype(int)
    hops = np.linalg.matrix_power(a, 3)  # walks of length 3 (self-loops allow shorter)
    i = {n: k for k, n in enumerate(g.nodes)}
    assert hops[i["P2_A"], i["P1_FT01"]] == 0  # P2_A - hub:P2 - hub:P4 - hub:P1 - P1_FT01 is 4 hops
    assert np.linalg.matrix_power(a, 4)[i["P2_A"], i["P1_FT01"]] > 0


def test_complete_window_ends_skip_nan_warmup() -> None:
    v = np.ones((12, 2))
    v[:3, 1] = np.nan
    np.testing.assert_array_equal(complete_window_ends(v, 4, 1), [7, 8, 9, 10, 11])
    np.testing.assert_array_equal(complete_window_ends(v, 4, 2), [7, 9, 11])
    assert complete_window_ends(v[:7], 4, 1).size == 0


def test_config_file_declares_a_consistent_plant() -> None:
    m = load_config(REPO / "model/configs/graph.yaml").model
    assert isinstance(m, GraphConfig)
    linked = {d for link in m.links for d in link}
    assert set(m.devices) <= linked, "every tagged device is piped to something"
    assert len(m.links) == len({frozenset(link) for link in m.links}) == 47
    assert all(t.startswith("P1_") for tags in m.devices.values() for t in tags)
    assert all(lag >= 1 for lag in m.balance_lags)


# --- detector --------------------------------------------------------------------------------------------


def test_skipped_relations_are_recorded(detector: GraphDetector) -> None:
    info = detector.describe()
    assert info["physics_nodes"] == [relation_name(VALVE), "physics:P1_FT01<-P1_FCV01Z"]
    assert info["relations_skipped"] == ["physics:P1_LIT01<-P1_LIT01+P1_FT01 (missing or constant tag)"]


def test_scores_are_causal(detector: GraphDetector) -> None:
    x = plant(400, 5)
    y = x.copy()
    y[300:] += 5.0
    a, b = detector.score(x), detector.score(y)
    np.testing.assert_array_equal(a[:300], b[:300])
    assert np.isnan(a[:13]).all()  # 5 s physics lag + 8 s window
    assert np.isfinite(a[13:]).all()


def test_stuck_valve_is_caught_by_its_physics_node(detector: GraphDetector) -> None:
    x = plant(600, 6)
    stuck = x.copy()
    stuck[300:, TAGS.index("P1_FCV01Z")] = stuck[300, TAGS.index("P1_FCV01Z")]
    nodes = detector.node_scores(stuck)
    clean = detector.node_scores(x)
    k = detector.graph.nodes.index(relation_name(VALVE))
    assert np.nanmax(nodes[320:, k]) > 5 * np.nanmax(clean[320:, k])
    assert np.nanmax(detector.score(stuck)[320:]) > 3 * np.nanmax(detector.score(x)[320:])


def test_one_process_fault_is_localised(detector: GraphDetector) -> None:
    x = plant(600, 7)
    x[300:400, TAGS.index("P2_B")] += 4.0
    s = detector.process_scores(x)
    assert detector.graph.processes() == ["P1", "P2"]
    assert np.argmax(s[300]) == 1  # the second the relation between P2_A and P2_B breaks
    assert s[300:310, 1].max() > 2 * s[300:310, 0].max()


def test_same_seed_same_scores(detector: GraphDetector) -> None:
    x: FloatArray = plant(300, 8)
    np.testing.assert_array_equal(fitted(7).score(x), detector.score(x))
