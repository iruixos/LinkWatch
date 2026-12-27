"""Independent lifetimes for concurrently monitored network interfaces."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from concurrent.futures import Future

from .core import Snapshot
from .hardware import Hardware
from .traffic import TrafficClassifier


@dataclass(eq=False)
class DeviceWatch:
    """One counter chain, history and set of bounded jobs per device.

    The dashboard may change its focus at any time without restarting this
    state. The GUI thread owns the object. Workers only return observations.
    """
    name: str
    identity: str
    classifier: TrafficClassifier
    physical: bool = False
    current: Snapshot = field(init=False)
    previous: Snapshot | None = None
    history: deque = field(default_factory=lambda: deque(maxlen=90))
    sample_times: deque = field(default_factory=lambda: deque(maxlen=90))
    graph_status: str = ''
    wifi_future: Future | None = None
    wifi_generation: int = 0
    wifi_cached: tuple | None = None
    association: tuple | None = None
    wifi_at: float = 0.
    wifi_started: float = 0.
    wifi_future_generation: int = 0
    neighbor_future: Future | None = None
    neighbor_next: float = 0.
    neighbor_status: str = 'Waiting for LLDP'
    last_neighbor: object | None = None
    hw_future: Future | None = None
    hw_generation: int = 0
    hw_next: float = 0.
    hw_meta_next: float = 0.
    hardware: Hardware = field(init=False)
    hw_previous: Hardware | None = None
    hw_status_previous: bool | None = None
    hw_future_generation: int | None = None

    def __post_init__(self):
        self.current = Snapshot(self.name)
        self.hardware = Hardware(self.name)

    def record_traffic(self, timestamp, sample):
        self.history.append(sample)
        self.sample_times.append(timestamp)

    def reset_hardware(self):
        self.hw_generation += 1
        self.hw_next = self.hw_meta_next = 0.
        self.hw_previous = self.hw_status_previous = None
        self.hardware = Hardware(self.name)

    def reset_neighbor_query(self):
        if self.neighbor_future is not None:
            self.neighbor_future.cancel()
            self.neighbor_future = None
        self.neighbor_next = 0.
        self.neighbor_status = 'Waiting for LLDP'

    def close(self):
        for job in (self.wifi_future, self.hw_future, self.neighbor_future):
            if job is not None:
                job.cancel()
        self.classifier.stop()
