"""Static DASH restart via the installed yt-dlp and an isolated HTTP server."""
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from link_downloader import dash_resume
from link_downloader.worker import SingleVideoDL
from public_network_fixture import LoopbackResolver

TASK = "d" * 32
PIECES = [bytes([i]) * 65536 for i in range(6)]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/video.m3u8":
            self.server.playlist_reads += 1
            body = self.server.playlist.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.end_headers()
            self.wfile.write(body)
            return
        index = int(self.path[1:])
        self.server.calls.append(index)
        if self.server.stop == index:
            self.send_error(500)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(PIECES[index])))
        self.end_headers()
        self.wfile.write(PIECES[index])


class DashRestartTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        server = self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.resolver = LoopbackResolver().map("fixture.public.test", server.server_port)
        self.addCleanup(self.resolver.restore)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"http://fixture.public.test:{server.server_port}/"
        self.info = dict(protocol="http_dash_segments", id="example", format_id="720p",
                         url=self.url, ext="mp4", vcodec="avc1", http_headers={},
                         fragments=[{"url": self.url + str(i)} for i in range(len(PIECES))])

    def attempt(self, stop=None):
        self.server.calls = []
        self.server.stop = stop
        stage = Path(tempfile.mkdtemp(dir=self.root))
        path = stage / "video.mp4"
        with SingleVideoDL(dict(quiet=True, noprogress=True, proxy="", retries=0,
                                fragment_retries=0, skip_unavailable_fragments=False,
                                ignoreerrors=True, no_warnings=True)) as engine:
            engine.dash_task = (TASK, stage)
            ok, _ = engine.dl(str(path), self.info.copy())
        if stop is None:
            self.assertTrue(ok)
            self.assertEqual(path.read_bytes(), b"".join(PIECES))
        else:
            self.assertFalse(ok)
        shutil.rmtree(stage)

    def test_native_restart_and_cleanup(self):
        self.attempt(4)
        self.assertTrue(dash_resume.available(self.root, TASK))
        self.assertNotIn(self.url, next(self.root.glob("*.json")).read_text())
        self.attempt()
        self.assertGreater(self.server.calls[0], 0)
        dash_resume.clear(self.root, TASK)
        self.assertFalse(list(self.root.iterdir()))

    def test_manifest_change_restarts(self):
        self.attempt(4)
        self.info["format_id"] = "1080p"
        self.attempt()
        self.assertEqual(self.server.calls[0], 0)

    def test_corrupt_checkpoint_restarts(self):
        self.attempt(4)
        next(self.root.glob("*.part")).write_bytes(b"broken")
        self.attempt()
        self.assertEqual(self.server.calls[0], 0)

    def test_unsupported_streams(self):
        for change in ({"is_live": True}, {"protocol": "m3u8_native"}, {"has_drm": True},
                       {"fragments": []}, {"requested_formats": [{}]}):
            self.assertIsNone(dash_resume.manifest(dict(self.info, **change)))

    def hls(self):
        self.server.playlist_reads = 0
        self.server.playlist = ("#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXT-X-PLAYLIST-TYPE:VOD\n"
                                + "".join(f"#EXTINF:5,\n{i}\n" for i in range(len(PIECES)))
                                + "#EXT-X-ENDLIST\n")
        self.info.pop("fragments")
        self.info.update(protocol="m3u8_native", url=self.url + "video.m3u8")

    def test_native_hls_resume_reads_each_manifest_once(self):
        self.hls()
        self.attempt(4)
        self.assertTrue(dash_resume.available(self.root, TASK))
        self.attempt()
        self.assertGreater(self.server.calls[0], 0)
        self.assertEqual(self.server.playlist_reads, 2)

    def test_changed_hls_manifest_restarts_from_zero(self):
        self.hls()
        self.attempt(4)
        self.server.playlist = self.server.playlist.replace("EXTINF:5", "EXTINF:4")
        self.attempt()
        self.assertEqual(self.server.calls[0], 0)

    def test_hls_excludes_live_encrypted_and_non_linear_playlists(self):
        self.hls()
        playlist = self.server.playlist
        for tag in ("#EXT-X-KEY:METHOD=AES-128", "#EXT-X-MAP:URI=init.mp4",
                    "#EXT-X-BYTERANGE:10", "#EXT-X-DISCONTINUITY", "#EXT-X-GAP",
                    "#EXT-X-STREAM-INF:BANDWIDTH=10"):
            value = playlist.replace("#EXTM3U", "#EXTM3U\n" + tag)
            self.assertIsNone(dash_resume.manifest(dict(self.info, hls_media_playlist_data=value)))
        self.assertIsNone(dash_resume.manifest(dict(self.info, is_live=True,
                                                    hls_media_playlist_data=playlist)))
        self.assertIsNone(dash_resume.manifest(dict(self.info, hls_media_playlist_data=
                                                    playlist.replace("#EXT-X-ENDLIST", ""))))
