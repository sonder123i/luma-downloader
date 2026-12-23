"""Test-only resolver seam for yt-dlp transport fixtures.

The production guard only connects to public addresses.  Offline fixtures bind
a local HTTP server and expose it through an otherwise-public hostname; this
helper maps that hostname to the fixture's loopback address by replacing the
single resolver seam, exactly like the other web-media tests.  No production
code contains a localhost exception.
"""
import socket

from link_downloader import web_media


class LoopbackResolver:
    """Map fixture hostnames to a local server for the duration of a test."""

    def __init__(self, host="fixture.public.test"):
        self.host = host
        self.original = None

    def map(self, host, port):
        if self.original is None:
            self.original = web_media.resolve_public_host
        real = self.original

        def resolve(name, requested_port):
            if name == host:
                return [(socket.AF_INET, ("127.0.0.1", port))]
            return real(name, requested_port)

        web_media.resolve_public_host = resolve
        return self

    def restore(self):
        if self.original is not None:
            web_media.resolve_public_host = self.original
            self.original = None
