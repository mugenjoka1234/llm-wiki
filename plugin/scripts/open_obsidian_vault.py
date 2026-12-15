#!/usr/bin/env python3
"""Register a folder as an Obsidian vault, via Obsidian's own config file.

`open -a Obsidian <path>` does NOT register a new vault — Obsidian only
loads vaults already present in its own registry (obsidian.json), silently
ignoring an unknown path argument. This writes the registry entry directly,
idempotently (safe to call more than once for the same path). Actually
launching/relaunching the app is left to the caller (shell), since that's
an OS-level side effect this script doesn't attempt.

Usage: open_obsidian_vault.py <vault_path> [--config <path>]

Exit codes:
  0  vault path is now registered (was newly added, or already present)
  1  config file does not exist — Obsidian has never been launched on this
     machine, so there's no registry to write to. Caller should fall back
     to `open -a Obsidian <vault_path>`, which shows the onboarding /
     vault-picker screen directly.

Prints one line to stdout: "registered" | "already-registered" | "no-config"
"""
import argparse
import json
import secrets
import sys
import time
from pathlib import Path

DEFAULT_CONFIG = Path.home() / "Library/Application Support/obsidian/obsidian.json"


def register_vault(config_path: Path, vault_path: str) -> str:
    if not config_path.exists():
        return "no-config"
    data = json.loads(config_path.read_text())
    vaults = data.setdefault("vaults", {})
    if any(v.get("path") == vault_path for v in vaults.values()):
        return "already-registered"
    vaults[secrets.token_hex(8)] = {
        "path": vault_path,
        "ts": int(time.time() * 1000),
        "open": True,
    }
    config_path.write_text(json.dumps(data, indent=4))
    return "registered"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("vault_path")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    args = parser.parse_args()

    result = register_vault(Path(args.config), args.vault_path)
    print(result)
    return 1 if result == "no-config" else 0


if __name__ == "__main__":
    sys.exit(main())
