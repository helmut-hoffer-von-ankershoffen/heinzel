"""Closed appearance signal vocabulary (ADR 0060)."""

from typing import Literal

Daypart = Literal["dawn", "morning", "day", "dusk", "evening", "night"]
Weather = Literal["clear", "clouds", "rain", "drizzle", "thunder", "snow", "fog", "wind", "heat", "cold"]
