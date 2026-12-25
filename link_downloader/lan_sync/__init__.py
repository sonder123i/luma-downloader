"""Zero-cloud LAN collaboration package (v0.5 L01–L04)."""

from .pairing import PairedDevice, PairingManager, ReplayGuard
from .protocol import (
    ALLOWED_MODES,
    PROTOCOL_VERSION,
    compute_signature,
    is_lan_ip,
    sanitize_filename,
    sanitize_handoff_url,
    scrub_config_bundle,
    sha256_hex,
    validate_handoff_payload,
    verify_signature,
)
from .transfer import TransferManager

__all__ = [
    "ALLOWED_MODES",
    "PROTOCOL_VERSION",
    "PairedDevice",
    "PairingManager",
    "ReplayGuard",
    "TransferManager",
    "compute_signature",
    "is_lan_ip",
    "sanitize_filename",
    "sanitize_handoff_url",
    "scrub_config_bundle",
    "sha256_hex",
    "validate_handoff_payload",
    "verify_signature",
]
