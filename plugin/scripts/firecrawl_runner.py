#!/usr/bin/env python3
"""Subprocess runner for the opt-in Firecrawl CLI backend.

Kept separate from fetch_sources.py so the network-fetching module never
also spawns processes: fetched web content is written to snapshot files
and is never executed. This module runs only the locally installed
firecrawl CLI with a fixed argv built by fetch_sources.
"""
from __future__ import annotations

import subprocess


def default_runner(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout
