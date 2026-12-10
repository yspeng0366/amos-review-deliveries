from .base import BaseAdapter, UnsupportedCapability, AdapterHealth, SubmitResult, SUBMIT_STATUSES
from .manual_handoff import ManualHandoffAdapter
from .mock_api import MockAPIAdapter
from .manus_cue import ManusCueAdapter

ADAPTERS = {"manual_handoff": ManualHandoffAdapter, "mock": MockAPIAdapter, "manus": ManusCueAdapter}
__all__ = ["BaseAdapter", "UnsupportedCapability", "AdapterHealth", "SubmitResult", "SUBMIT_STATUSES", "ManualHandoffAdapter", "MockAPIAdapter", "ManusCueAdapter", "ADAPTERS"]
