"""Reusable offline fixtures for the independent parity127 acceptance suite.

Everything here is local-only: generated distinguishable media samples, a
loopback view/TLS fixture, and a worker shim that executes the real
``link_downloader.worker`` code with only the network/extractor seam replaced.
No real user directory, account, download folder or network is used.
"""
