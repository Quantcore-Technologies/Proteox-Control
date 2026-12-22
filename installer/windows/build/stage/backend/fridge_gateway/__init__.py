"""Fridge gateway: read-only aggregation service for the Proteox dilution refrigerator.

Every upstream interaction is a read (HTTP GET or a DECS getter RPC). Nothing in this
package can send a set/control command to the instrument.
"""
from pathlib import Path


def _read_version():
    # One version for everything: proteox-control/version.txt in the repo, <install dir>\version.txt when
    # installed (written by the installer build). The dashboard shows the gateway's value.
    try:
        return (Path(__file__).resolve().parents[2] / "version.txt").read_text(encoding="utf-8-sig").strip() or "0.0.0"
    except OSError:
        return "0.0.0-dev"


__version__ = _read_version()
