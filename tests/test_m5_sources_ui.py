import unittest
import test_m5_bundle_ui as base
from test_m5_ui import URL


class Policy(unittest.TestCase):
    setUpClass=classmethod(base.Bundle.setUpClass.__func__)
    setUp=base.Bundle.setUp
    start=base.Bundle.start
    queue=base.Bundle.queue

    def ready(self):
        p=self.start(URL)
        p.video_parsed(dict(kind="result",title="测试",heights=[720],video_codecs={"720":["h264"]},
            source_choices={"720":{"compatible-h264":"720p · H.264 · SDR · AAC"}}))
        return p

    def test_single(self):
        p=self.ready()
        p.quality.setCurrentIndex(1)
        p.video_codec.setCurrentIndex(1)
        p.policy.setCurrentIndex(p.policy.findData("compatible"))
        self.assertIn("AAC",p.source_hint.text())
        p.add_entry(p.entries[0])
        args=p.video.enqueue.call_args.kwargs
        self.assertEqual((args["policy"],args["height"],args["video_codec"]),("compatible",720,"h264"))

    def test_audio(self):
        p=self.ready()
        p.output_mode.setCurrentIndex(p.output_mode.findData("original_audio"))
        self.assertTrue(p.policy.isHidden())
        p.add_entry(p.entries[0])
        args=p.video.enqueue.call_args.kwargs
        self.assertEqual(args["operation"],"download_original_audio")
        self.assertIsNone(args["height"])
        self.assertNotIn("policy",args)

    def test_batch(self):
        p=self.ready()
        p.batch_policy.setCurrentIndex(p.batch_policy.findData("compact"))
        p.add_all_ready()
        self.assertEqual(p.video.enqueue.call_args.kwargs["policy"],"compact")

    def test_reload(self):
        q=self.queue()
        args=dict(url=URL,name="演示",directory=str(self.root),height=720)
        self.assertIsNone(q.enqueue(**args,policy="unknown"))
        self.assertIsNone(q.enqueue(**args,operation="download_original_audio",policy="quality"))
        task=q.enqueue(**args,policy="quality")
        q.shutdown()
        other=self.queue()
        other.retry(task["id"])
        other.start_next()
        self.assertEqual(other.worker.start_video.call_args.kwargs["policy"],"quality")
        other.active.clear()
