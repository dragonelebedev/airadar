"""Nepārtrauktās mācīšanās konveijers: datu vākšana no kamerām, iezīmēšana, sintētiskie LV numuri,
LV numuru OCR, detektoru pielāgošana, modeļu reģistrs ar drošu aktivizēšanu."""
from __future__ import annotations

from .common import disable_wmi_queries as _disable_wmi_queries

# Windows/Python 3.12: novērš nejaušu procesa avāriju 0xC000070A (sk. common.disable_wmi_queries).
_disable_wmi_queries()
