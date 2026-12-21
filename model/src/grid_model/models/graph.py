"""Physics-informed graph forecaster (ADR 0016).

Every node is a sensor tag, a physics check, a plant device or a process hub. A node exchanges information
only along declared edges: a tag with its device, a device with the devices it is piped to (the HAI authors'
published boiler graph), a physics check with the tags of its relation, every tag and check with its process
hub, and the hubs through the HIL hub. With `rounds` message passes, information travels `rounds` edges.
Each observed node (tags and physics checks) summarises its own last `window` seconds, the nodes pass
messages along the edges, and each tag forecasts its next value. A tag's evidence is its forecast error; a
physics check's evidence is its own residual, which should be 0. Score = the worst node's evidence in units of
its normal spread; the process holding that node is where the alarm points.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import torch
from torch import nn

from grid_model.config import GraphConfig, PhysicsPair
from grid_model.models.base import FloatArray, per_tag_scale
from grid_model.models.physics import LagModels
from grid_model.models.subsystem import group_of

log = logging.getLogger(__name__)

BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

_SCORE_BATCH = 2048


def relation_name(p: PhysicsPair) -> str:
    return f"physics:{p.target}<-{'+'.join(p.inputs)}"


@dataclass(frozen=True)
class PlantGraph:
    """Nodes in order: observed (tags, then physics checks), then hidden (devices, then hubs)."""

    nodes: list[str]
    observed: int
    process: list[str]  # process of each observed node
    adjacency: BoolArray  # (nodes, nodes), symmetric, with self-loops
    device_tags_absent: list[str]  # declared device tags missing or constant here

    def processes(self) -> list[str]:
        return sorted(set(self.process))


def build_graph(tags: list[str], relations: list[PhysicsPair], config: GraphConfig) -> PlantGraph:
    """The declared plant graph over the tags present. Devices whose tags are all absent stay as hidden nodes,
    so the piping between the devices that remain is unchanged."""
    physics = [relation_name(p) for p in relations]
    process = [group_of(t) for t in tags] + [group_of(p.target) for p in relations]
    devices = sorted({*config.devices, *(d for link in config.links for d in link)})
    hubs = sorted({*process, *(h for link in config.hub_links for h in link)})
    nodes = [*tags, *physics, *(f"device:{d}" for d in devices), *(f"hub:{h}" for h in hubs)]
    index = {n: i for i, n in enumerate(nodes)}
    adjacency = np.eye(len(nodes), dtype=np.bool_)

    def connect(a: str, b: str) -> None:
        adjacency[index[a], index[b]] = adjacency[index[b], index[a]] = True

    absent: list[str] = []
    for device, device_tags in config.devices.items():
        for t in device_tags:
            if t in index:
                connect(t, f"device:{device}")
            else:
                absent.append(t)
    for a, b in config.links:
        connect(f"device:{a}", f"device:{b}")
    for name, p in zip(physics, relations, strict=True):
        for t in [p.target, *p.inputs]:
            connect(name, t)
    for name, proc in zip(nodes[: len(process)], process, strict=True):
        connect(name, f"hub:{proc}")
    for a, b in config.hub_links:
        connect(f"hub:{a}", f"hub:{b}")
    return PlantGraph(nodes, len(tags) + len(physics), process, adjacency, absent)


class GraphForecaster(nn.Module):
    """(batch, window, observed) -> (batch, targets): the first `targets` observed nodes' next values, as last
    value + a change computed on the plant graph."""

    def __init__(
        self, adjacency: BoolArray, observed: int, targets: int, window: int, hidden: int, rounds: int
    ) -> None:
        super().__init__()
        n = adjacency.shape[0]
        self.observed = observed
        self.targets = targets
        self.hidden = hidden
        self.encoder = nn.Sequential(nn.Linear(window, hidden), nn.ReLU(), nn.Linear(hidden, hidden))
        self.embedding = nn.Parameter(0.1 * torch.randn(n, hidden))
        self.qkv = nn.ModuleList(nn.Linear(hidden, 3 * hidden) for _ in range(rounds))
        self.mix = nn.ModuleList(nn.Linear(hidden, hidden) for _ in range(rounds))
        self.norm = nn.ModuleList(nn.LayerNorm(hidden) for _ in range(rounds))
        self.head = nn.Linear(hidden, 1)
        self.register_buffer("blocked", torch.from_numpy(~adjacency))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        own = self.encoder(x.transpose(1, 2))  # (B, observed, hidden): each node sees only its own history
        rest = own.new_zeros(x.shape[0], self.embedding.shape[0] - self.observed, self.hidden)
        h = torch.cat([own, rest], dim=1) + self.embedding
        for qkv, mix, norm in zip(self.qkv, self.mix, self.norm, strict=True):
            q, k, v = qkv(h).chunk(3, dim=-1)
            weights = (q @ k.transpose(1, 2)) / math.sqrt(self.hidden)
            weights = weights.masked_fill(self.blocked, float("-inf")).softmax(dim=-1)
            h = norm(h + torch.relu(mix(weights @ v)))
        return x[:, -1, : self.targets] + self.head(h[:, : self.targets]).squeeze(-1)


def complete_window_ends(values: FloatArray, window: int, stride: int) -> IntArray:
    """Rows t whose window [t - window, t] (history and target) has no NaN; every `stride`-th of them."""
    finite = np.isfinite(values).all(axis=1)
    run = np.concatenate([[0], np.cumsum(finite)])
    t = np.arange(window, values.shape[0])
    ok = t[run[t + 1] - run[t - window] == window + 1]
    return ok[::stride].astype(np.int64)


def _relations(
    pairs: list[PhysicsPair], lags: list[int], tags: list[str]
) -> tuple[LagModels | None, list[str]]:
    usable = [p for p in pairs if all(t in tags for t in [p.target, *p.inputs])]
    skipped = [f"{relation_name(p)} (missing or constant tag)" for p in pairs if p not in usable]
    return (LagModels(usable, lags, tags) if usable else None), skipped


class GraphDetector:
    def __init__(self, config: GraphConfig, seed: int, tags: list[str]) -> None:
        self.config = config
        self.seed = seed
        self.pairs, skipped_pairs = _relations(config.pairs, config.lags, tags)
        self.balances, skipped_balances = _relations(config.balances, config.balance_lags, tags)
        self.skipped = skipped_pairs + skipped_balances
        self.relations = [p for m in (self.pairs, self.balances) if m is not None for p in m.used]
        self.graph = build_graph(tags, self.relations, config)
        torch.manual_seed(seed)
        self.tags = len(tags)
        self.net = GraphForecaster(
            self.graph.adjacency, self.graph.observed, self.tags, config.window, config.hidden, config.rounds
        )
        self.physics_scale: FloatArray | None = None
        self.scale: FloatArray | None = None
        self.history: list[dict[str, float]] = []

    def _physics(self, values: FloatArray) -> FloatArray:
        cols = [m.residuals(values) for m in (self.pairs, self.balances) if m is not None]
        return np.column_stack(cols) if cols else np.empty((values.shape[0], 0))

    def node_values(self, values: FloatArray) -> FloatArray:
        """(T, observed): the tags, then each physics residual in units of its spread on fit data."""
        if self.physics_scale is None:
            raise RuntimeError("fit before node_values")
        return np.column_stack([values, self._physics(values) / self.physics_scale])

    def _windows(self, nodes: torch.Tensor, ends: torch.Tensor) -> torch.Tensor:
        offsets = torch.arange(-self.config.window, 0)
        return nodes[ends[:, None] + offsets[None, :]]

    def _stack(self, segments: list[FloatArray], stride: int) -> tuple[torch.Tensor, torch.Tensor]:
        """All segments' node values back to back, and the window ends (no window crosses a segment)."""
        nodes = [self.node_values(s) for s in segments]
        starts = np.cumsum([0, *(n.shape[0] for n in nodes)])[:-1]
        ends = np.concatenate(
            [
                s + complete_window_ends(n, self.config.window, stride)
                for s, n in zip(starts, nodes, strict=True)
            ]
        )
        if ends.size == 0:
            raise ValueError(f"no segment has a complete {self.config.window} s window")
        return torch.from_numpy(np.concatenate(nodes)).float(), torch.from_numpy(ends)

    def _loss(self, nodes: torch.Tensor, ends: torch.Tensor) -> float:
        self.net.eval()
        total = 0.0
        with torch.no_grad():
            for i in range(0, ends.shape[0], _SCORE_BATCH):
                e = ends[i : i + _SCORE_BATCH]
                pred = self.net(self._windows(nodes, e))
                total += float(nn.functional.mse_loss(pred, nodes[e, : self.tags], reduction="sum"))
        return total / (ends.shape[0] * self.tags)

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        cfg = self.config
        torch.set_num_threads(cfg.threads)
        torch.use_deterministic_algorithms(True)
        torch.manual_seed(self.seed)
        for m in (self.pairs, self.balances):
            if m is not None:
                m.fit(fit)
        self.physics_scale = per_tag_scale([self._physics(v) for v in fit])
        nodes, ends = self._stack(fit, cfg.train_stride)
        val_nodes, val_ends = self._stack(val, cfg.train_stride)
        gen = torch.Generator().manual_seed(self.seed)
        opt = torch.optim.Adam(self.net.parameters(), lr=cfg.learning_rate)
        best = float("inf")
        best_state = {k: v.clone() for k, v in self.net.state_dict().items()}
        stale = 0
        for epoch in range(cfg.epochs):
            self.net.train()
            order = ends[torch.randperm(ends.shape[0], generator=gen)]
            for i in range(0, order.shape[0], cfg.batch_size):
                e = order[i : i + cfg.batch_size]
                opt.zero_grad()
                loss = nn.functional.mse_loss(self.net(self._windows(nodes, e)), nodes[e, : self.tags])
                loss.backward()
                opt.step()
            train_loss, val_loss = self._loss(nodes, ends), self._loss(val_nodes, val_ends)
            self.history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})
            log.info("epoch=%d train_loss=%.5f val_loss=%.5f", epoch, train_loss, val_loss)
            if val_loss < best:
                best, stale = val_loss, 0
                best_state = {k: v.clone() for k, v in self.net.state_dict().items()}
            else:
                stale += 1
                if stale >= cfg.patience:
                    break
        self.net.load_state_dict(best_state)
        self.scale = per_tag_scale([self.residual(v) for v in val])

    def residual(self, values: FloatArray) -> FloatArray:
        """(T, observed): tags minus their forecast, then the physics residuals themselves (a physics check's
        expected value is 0, so its level is the evidence; a forecast would copy a sustained break). NaN until
        a complete window exists."""
        nodes = self.node_values(values)
        out = np.full(nodes.shape, np.nan)
        ends = complete_window_ends(nodes, self.config.window, 1)
        x = torch.from_numpy(nodes).float()
        self.net.eval()
        with torch.no_grad():
            for i in range(0, ends.size, _SCORE_BATCH):
                e = ends[i : i + _SCORE_BATCH]
                forecast = self.net(self._windows(x, torch.from_numpy(e))).double().numpy()
                out[e, : self.tags] = nodes[e, : self.tags] - forecast
                out[e, self.tags :] = nodes[e, self.tags :]
        return out

    def node_scores(self, values: FloatArray) -> FloatArray:
        """(T, observed): each node's |error| in units of its normal error spread; NaN during warm-up."""
        if self.scale is None:
            raise RuntimeError("fit before score")
        return np.abs(self.residual(values)) / self.scale

    def score(self, values: FloatArray) -> FloatArray:
        s = self.node_scores(values)
        out = np.full(s.shape[0], np.nan)
        ready = np.isfinite(s).all(axis=1)
        out[ready] = s[ready].max(axis=1)
        return out

    def process_scores(self, values: FloatArray) -> FloatArray:
        """(T, processes), columns in `graph.processes()` order: the worst node of each process."""
        s = self.node_scores(values)
        owner = np.array(self.graph.process)
        return np.column_stack([s[:, owner == p].max(axis=1) for p in self.graph.processes()])

    def describe(self) -> dict[str, object]:
        a = self.graph.adjacency
        return {
            "architecture": "physics-informed graph forecaster (t+1) on the declared plant graph",
            "window": self.config.window,
            "nodes": len(self.graph.nodes),
            "observed_nodes": self.graph.observed,
            "edges": int((a.sum() - a.shape[0]) // 2),
            "physics_nodes": [relation_name(p) for p in self.relations],
            "relations_skipped": self.skipped,
            "device_tags_absent": self.graph.device_tags_absent,
            "parameters": sum(p.numel() for p in self.net.parameters()),
            "epochs_run": len(self.history),
            "history": self.history,
        }
