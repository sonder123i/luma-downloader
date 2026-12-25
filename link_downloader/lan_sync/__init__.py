"""Zero-cloud LAN collaboration package (v0.5 L01–L04)."""

from .discovery import (
    DEFAULT_DISCOVERY_PORT,
    DEFAULT_MULTICAST_GROUP,
    DISCOVERY_PROTO,
    LanDiscoveryService,
    PeerCache,
    build_discovery_packet,
    parse_discovery_packet,
    scan_lan_subnet,
)
from .localsend_compat import (
    LOCALSEND_DEFAULT_PORT,
    LOCALSEND_MULTICAST_GROUP,
    LocalSendClient,
    LocalSendError,
    discover_localsend_peers,
    parse_localsend_peer,
)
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
from .tls import (
    SelfSignedCert,
    build_pinned_client_ssl_context,
    cert_fingerprint_sha256,
    generate_self_signed_cert,
    is_valid_tls_pin,
    verify_peer_fingerprint,
)
from .transfer import TransferManager

__all__ = [
    "ALLOWED_MODES",
    "DEFAULT_DISCOVERY_PORT",
    "DEFAULT_MULTICAST_GROUP",
    "DISCOVERY_PROTO",
    "LOCALSEND_DEFAULT_PORT",
    "LOCALSEND_MULTICAST_GROUP",
    "PROTOCOL_VERSION",
    "LanDiscoveryService",
    "LocalSendClient",
    "LocalSendError",
    "PairedDevice",
    "PairingManager",
    "PeerCache",
    "ReplayGuard",
    "SelfSignedCert",
    "TransferManager",
    "build_discovery_packet",
    "build_pinned_client_ssl_context",
    "cert_fingerprint_sha256",
    "compute_signature",
    "discover_localsend_peers",
    "generate_self_signed_cert",
    "is_lan_ip",
    "is_valid_tls_pin",
    "parse_discovery_packet",
    "parse_localsend_peer",
    "sanitize_filename",
    "sanitize_handoff_url",
    "scan_lan_subnet",
    "scrub_config_bundle",
    "sha256_hex",
    "validate_handoff_payload",
    "verify_peer_fingerprint",
    "verify_signature",
]
