"""Offline regression for the public-address guard on the video channel."""
import socket
import unittest

from link_downloader import public_network, web_media, worker


class PublicNetworkTest(unittest.TestCase):
    def test_check_url_blocks_loopback_and_metadata_literals(self):
        for url in (
            "http://127.0.0.1:8000/internal/admin",
            "https://169.254.169.254/latest/meta-data/",
            "http://localhost:8000/a",
            "http://[::1]/a",
            "http://10.1.2.3/a",
            "file:///etc/passwd",
        ):
            with self.subTest(url=url):
                with self.assertRaises(worker.UserError):
                    worker.check_url(url)

    def test_validate_url_uses_validated_resolver(self):
        original = web_media.resolve_public_host
        seen = []

        def resolver(host, port):
            seen.append((host, port))
            return [(socket.AF_INET, ("93.184.216.34", port))]

        web_media.resolve_public_host = resolver
        try:
            url, origin, addresses = public_network.validate_url(
                "https://video.example.test/clip")
            self.assertEqual(origin, ("video.example.test", 443))
            self.assertEqual(seen, [("video.example.test", 443)])
            self.assertTrue(addresses)
        finally:
            web_media.resolve_public_host = original

    def test_guarded_director_has_single_handler(self):
        with worker.SingleVideoDL({"quiet": True, "proxy": ""}) as engine:
            self.assertEqual(list(engine._request_director.handlers), ["GuardedUrllib"])


if __name__ == "__main__":
    unittest.main()
