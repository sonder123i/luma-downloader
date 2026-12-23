"""Validate user-supplied URLs for the yt-dlp video channel.

Every outbound request must first pass through :func:`public_network.validate_url`
which enforces http/https and public resolved addresses.  This thin seam keeps
the guard in one place so callers can replace only this function when testing
against a local fixture.
"""

from __future__ import annotations

from . import public_network


def check_url(url):
    """Reject invalid URLs and unsafe IP literals at the entry point."""
    public_network.check_syntax(url)
