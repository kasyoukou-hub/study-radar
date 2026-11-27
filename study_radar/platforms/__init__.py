"""Platform adapters. Add a new LMS by implementing platforms.base.Platform."""

from __future__ import annotations

from .base import Platform


def get_platform(name: str, base_url: str) -> Platform:
    if name == "moodle":
        from .moodle import MoodlePlatform

        return MoodlePlatform(base_url)
    if name == "canvas":
        from .canvas import CanvasPlatform

        return CanvasPlatform(base_url)
    raise ValueError(f"unknown platform: {name}")
