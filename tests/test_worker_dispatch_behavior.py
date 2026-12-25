"""Offline behavior contracts for selected link_downloader.worker._run entries.

Covers expand_share, inspect_web_media, download_web_media,
inspect_douyin_series and download_danmaku by invoking the real ``worker._run``.
Only seams are patched; network, subprocesses, yt-dlp engines, login sessions
and unrelated handlers are tripwired to fail explicitly. Synthetic data only.
"""

import ast
import contextlib
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import ANY, Mock, call, patch

from link_downloader import (
    batch_quality,
    bilibili,
    danmaku_ass,
    danmaku_download,
    domestic_share,
    domestic_short_links,
    douyin_gallery,
    douyin_series,
    ffprog,
    instagram_gallery,
    kuaishou_gallery,
    product_check,
    web_media,
    worker,
    x_gallery,
    xiaohongshu_gallery,
)

ROOT = Path(__file__).resolve().parents[1]
TMP_BASE = ROOT / ".tmp" / "batch-4" / "010B"


def _deny(label):
    def _blocked(*args, **kwargs):
        raise AssertionError(f"unexpected external/engine call: {label}")
    return _blocked


def _attached(parent, name, **kwargs):
    mock = Mock(name=name, **kwargs)
    parent.attach_mock(mock, name)
    return mock


def _send_frames(send_mock, kind=None):
    frames = send_mock.call_args_list
    if kind is None:
        return list(frames)
    return [c for c in frames if c.args and c.args[0] == kind]


@contextlib.contextmanager
def _sandbox():
    """Yield a parent mock tracing all seams; restore every global on exit."""
    parent = Mock(name="trace_root")
    send = _attached(parent, "send")
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(worker, "send", send))

        # Hard external-side-effect guards (patch Popen method, keep class).
        stack.enter_context(patch.object(socket.socket, "connect", _deny("socket.connect")))
        stack.enter_context(patch.object(socket.socket, "connect_ex", _deny("socket.connect_ex")))
        stack.enter_context(patch.object(socket, "create_connection", _deny("socket.create_connection")))
        stack.enter_context(patch.object(subprocess.Popen, "_execute_child", _deny("Popen._execute_child")))

        # yt-dlp / engine construction, URL guard and default download tail.
        for obj, attr in (
            (worker, "SingleVideoDL"),
            (worker, "YoutubeDL"),
            (worker, "check_engines"),
            (worker, "check_url"),
            (batch_quality, "constraint_for"),
            (ffprog, "install"),
            (bilibili, "video_ref"),
            (web_media, "open_public"),
            (web_media, "_request"),
            (product_check, "run"),
        ):
            label = f"{getattr(obj, '__name__', type(obj).__name__).rsplit('.', 1)[-1]}.{attr}"
            trip = _attached(parent, f"trip_{label.replace('.', '_')}")
            trip.side_effect = AssertionError(f"unexpected engine/external call: {label}")
            stack.enter_context(patch.object(obj, attr, trip))

        # Seams belonging to sibling handlers must never be entered.
        for obj, attr in (
            (domestic_short_links, "short_ref"),
            (domestic_short_links, "resolve"),
            (douyin_gallery, "inspect_gallery"),
            (douyin_gallery, "download_media"),
            (kuaishou_gallery, "inspect_gallery"),
            (kuaishou_gallery, "download_media"),
            (instagram_gallery, "inspect_gallery"),
            (instagram_gallery, "download_media"),
            (x_gallery, "inspect_gallery"),
            (x_gallery, "download_media"),
            (xiaohongshu_gallery, "gallery_ref"),
        ):
            label = f"{obj.__name__.rsplit('.', 1)[-1]}.{attr}"
            trip = _attached(parent, f"trip_{label.replace('.', '_')}")
            trip.side_effect = AssertionError(f"wrong handler entered: {label}")
            stack.enter_context(patch.object(obj, attr, trip))

        yield parent, send


def _compile_run_mutant(transform):
    """Compile an in-memory mutated copy of worker._run (never writes a file)."""
    path = Path(worker.__file__)
    source = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source)
    fn = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_run"
    )
    segment = ast.get_source_segment(source, fn)
    mutated = transform(segment)
    if mutated == segment:
        raise AssertionError("mutation pattern did not match worker._run")
    body = mutated.split("\n", 1)[1]
    namespace = dict(vars(worker))
    exec(compile(f"def _mut(request):\n{body}", str(path), "exec"), namespace)
    return namespace["_mut"]


class ExpandShareBehaviorTests(unittest.TestCase):
    URL = "https://example.invalid/s/token01?p=2"
    TARGET = "https://example.invalid/video/final?p=2"

    def _case(self, *, expand_return=TARGET, expand_error=None, mutator=None):
        req = {"operation": "expand_share", "url": self.URL}
        with _sandbox() as (parent, send):
            kwargs = {"side_effect": expand_error} if expand_error is not None else {"return_value": expand_return}
            ex = _attached(parent, "expand", **kwargs)
            with patch.object(domestic_share, "expand", ex):
                fn = _compile_run_mutant(mutator) if mutator else worker._run
                try:
                    fn(req)
                except Exception as exc:
                    return (exc, req, parent, send, ex)
                return (None, req, parent, send, ex)

    def _verify_success(self, outcome, expected_url):
        exc, req, parent, send, ex = outcome
        self.assertIsNone(exc)
        ex.assert_called_once_with(self.URL)
        self.assertIs(ex.call_args.args[0], req["url"])
        self.assertEqual(parent.mock_calls, [
            call.expand(self.URL),
            call.send("result", expanded_url=expected_url),
        ])

    def test_success_passes_original_url_and_emits_one_result_then_returns(self):
        outcome = self._case()
        self._verify_success(outcome, self.TARGET)

    def test_local_import_patches_source_module_not_worker_attribute(self):
        self.assertFalse(hasattr(worker, "expand"))
        exc, req, parent, send, ex = self._case()
        self.assertIsNone(exc)
        ex.assert_called_once_with(self.URL)

    def test_empty_string_expansion_is_forwarded_unchanged(self):
        outcome = self._case(expand_return="")
        self._verify_success(outcome, "")

    def test_error_propagates_without_any_frame(self):
        err = web_media.WebMediaError("合成短链展开失败")
        exc, req, parent, send, ex = self._case(expand_error=err)
        self.assertIs(exc, err)
        send.assert_not_called()
        self.assertEqual(parent.mock_calls, [call.expand(self.URL)])


class WebMediaBehaviorTests(unittest.TestCase):
    def _case(self, operation, *, result=None, run_error=None, emit_progress=True, mutator=None):
        url = f"https://example.invalid/media/{operation}?id=42"
        stage = "synthetic-stage"
        req = {"operation": operation, "url": url, "stage": stage}
        if result is None:
            result = {"kind": "result", "title": "合成标题", "entries": [{"id": "m1"}], "extra": None}
        with _sandbox() as (parent, send):
            def fake_run(request_arg, *, send, engine_dir):
                if emit_progress:
                    send("progress", text="正在读取网页媒体", percent=10)
                if run_error is not None:
                    raise run_error
                return result

            run_mock = _attached(parent, "web_media_run", side_effect=fake_run)
            with patch.object(web_media, "run", run_mock):
                fn = _compile_run_mutant(mutator) if mutator else worker._run
                try:
                    fn(req)
                except Exception as exc:
                    return (exc, req, result, parent, send, run_mock)
                return (None, req, result, parent, send, run_mock)

    def test_inspect_success_receives_request_callback_engine_and_lossless_result(self):
        exc, req, result, parent, send, run_mock = self._case("inspect_web_media")
        self.assertIsNone(exc)
        run_mock.assert_called_once()
        self.assertIs(run_mock.call_args.args[0], req)
        self.assertIs(run_mock.call_args.kwargs["send"], send)
        engine_dir = run_mock.call_args.kwargs["engine_dir"]
        self.assertIs(engine_dir, worker.ENGINE_DIR)
        self.assertIsInstance(engine_dir, Path)
        self.assertEqual(parent.mock_calls, [
            call.web_media_run(req, send=send, engine_dir=worker.ENGINE_DIR),
            call.send("progress", text="正在读取网页媒体", percent=10),
            call.send(**result),
        ])
        self.assertEqual(send.call_args_list[-1], call(**result))
        self.assertEqual(send.call_args_list[-1].args, ())

    def test_download_success_forwards_filename_dict_unchanged(self):
        result = {"kind": "result", "filename": "合成媒体.webm", "bytes": 1234}
        exc, req, _, parent, send, run_mock = self._case(
            "download_web_media", result=result, emit_progress=False
        )
        self.assertIsNone(exc)
        self.assertIs(run_mock.call_args.args[0], req)
        self.assertIs(run_mock.call_args.kwargs["send"], send)
        self.assertEqual(run_mock.call_args.kwargs["engine_dir"], worker.ENGINE_DIR)
        self.assertEqual(parent.mock_calls, [
            call.web_media_run(req, send=send, engine_dir=worker.ENGINE_DIR),
            call.send(**result),
        ])

    def test_inspect_error_propagates_without_frames(self):
        err = web_media.WebMediaError("合成网页解析失败")
        exc, req, _, parent, send, run_mock = self._case(
            "inspect_web_media", run_error=err, emit_progress=False
        )
        self.assertIs(exc, err)
        send.assert_not_called()
        self.assertEqual(parent.mock_calls, [
            call.web_media_run(req, send=send, engine_dir=worker.ENGINE_DIR),
        ])

    def test_download_error_after_progress_has_no_success_frame(self):
        err = web_media.WebMediaError("合成网页下载中断")
        exc, req, _, parent, send, run_mock = self._case(
            "download_web_media", run_error=err, emit_progress=True
        )
        self.assertIs(exc, err)
        self.assertEqual(_send_frames(send, "result"), [])
        self.assertEqual(parent.mock_calls, [
            call.web_media_run(req, send=send, engine_dir=worker.ENGINE_DIR),
            call.send("progress", text="正在读取网页媒体", percent=10),
        ])


class DouyinSeriesBehaviorTests(unittest.TestCase):
    URL = "https://example.invalid/collection/7001"

    def _case(self, inspect_result=("合成合集", []), error=None, mutator=None):
        req = {
            "operation": "inspect_douyin_series",
            "url": self.URL,
            "referer_url": "https://example.invalid/wrong-referer",
        }
        with _sandbox() as (parent, send):
            kwargs = {"side_effect": error} if error is not None else {"return_value": inspect_result}
            inspect_mock = _attached(parent, "series_inspect", **kwargs)
            with patch.object(douyin_series, "inspect", inspect_mock):
                fn = _compile_run_mutant(mutator) if mutator else worker._run
                try:
                    fn(req)
                except Exception as exc:
                    return (exc, req, parent, send, inspect_mock)
                return (None, req, parent, send, inspect_mock)

    def test_success_preserves_title_and_unsorted_entry_order(self):
        rows = [{"id": "b", "title": "第三集"}, {"id": "a", "title": "第一集"}, {"id": "b", "title": "第三集重列"}]
        exc, req, parent, send, inspect_mock = self._case(("合集：测试", rows))
        self.assertIsNone(exc)
        inspect_mock.assert_called_once_with(self.URL)
        self.assertEqual(parent.mock_calls, [
            call.series_inspect(self.URL),
            call.send("result", title="合集：测试", entries=rows),
        ])

    def test_empty_result_still_sends_one_result_frame(self):
        exc, req, parent, send, inspect_mock = self._case(("空合集", []))
        self.assertIsNone(exc)
        self.assertEqual(parent.mock_calls, [
            call.series_inspect(self.URL),
            call.send("result", title="空合集", entries=[]),
        ])

    def test_error_propagates_unchanged_without_frames(self):
        err = douyin_gallery.GalleryError("合成合集读取失败")
        exc, req, parent, send, inspect_mock = self._case(error=err)
        self.assertIs(exc, err)
        send.assert_not_called()
        self.assertEqual(parent.mock_calls, [call.series_inspect(self.URL)])


class DanmakuBehaviorTests(unittest.TestCase):
    URL = "https://example.invalid/video/BV1xx411c7mD?p=7"
    STAGE = "synthetic-danmaku-stage"
    PAGE = 7
    CID = 987654321
    TITLE = "合成弹幕分集"
    RAW_NAME = "合成弹幕分集 · P7（弹幕）.xml"

    def _case(self, request_extra=None, *, resolve_error=None, download_error=None,
              convert_return=None, convert_error=None, mutator=None, progress_steps=None):
        req = {"operation": "download_danmaku", "url": self.URL, "stage": self.STAGE}
        if request_extra:
            req.update(request_extra)
        steps = progress_steps if progress_steps is not None else [("正在下载弹幕…", 0), ("正在保存弹幕…", None)]
        with _sandbox() as (parent, send):
            resolve_mock = _attached(parent, "resolve_page")
            if resolve_error is not None:
                resolve_mock.side_effect = resolve_error
            else:
                resolve_mock.return_value = (self.PAGE, self.CID, self.TITLE)

            def fake_download(cid, page, stage_path, *, title, progress):
                for text, percent in steps:
                    progress(text, percent)
                if download_error is not None:
                    raise download_error
                return self.RAW_NAME

            dl_mock = _attached(parent, "download_danmaku", side_effect=fake_download)
            conv_kwargs = {}
            if convert_error is not None:
                conv_kwargs["side_effect"] = convert_error
            else:
                conv_kwargs["return_value"] = convert_return if convert_return is not None else "converted.ass"
            conv_mock = _attached(parent, "convert_danmaku", **conv_kwargs)

            with contextlib.ExitStack() as stack:
                stack.enter_context(patch.object(danmaku_download, "resolve_page", resolve_mock))
                stack.enter_context(patch.object(danmaku_download, "download_danmaku", dl_mock))
                stack.enter_context(patch.object(danmaku_ass, "convert", conv_mock))
                fn = _compile_run_mutant(mutator) if mutator else worker._run
                try:
                    fn(req)
                except Exception as exc:
                    return (exc, req, parent, send, resolve_mock, dl_mock, conv_mock)
                return (None, req, parent, send, resolve_mock, dl_mock, conv_mock)

    def _expected_progress_calls(self, steps):
        return [call.send("progress", text=t, percent=p) for t, p in steps]

    def _assert_download_call(self, dl_mock, stage_path):
        dl_mock.assert_called_once()
        args, kwargs = dl_mock.call_args
        self.assertEqual(len(args), 3)
        self.assertEqual(args[0], self.CID)
        self.assertEqual(args[1], self.PAGE)
        self.assertIsInstance(stage_path, Path)
        self.assertNotIsInstance(stage_path, str)
        self.assertEqual(args[2], stage_path)
        self.assertEqual(kwargs["title"], self.TITLE)
        self.assertTrue(callable(kwargs["progress"]))

    def _verify_missing_area(self, outcome):
        steps = [("正在下载弹幕…", 0), ("正在保存弹幕…", None)]
        exc, req, parent, send, resolve_mock, dl_mock, conv_mock = outcome
        self.assertIsNone(exc)
        resolve_mock.assert_called_once_with(self.URL)
        self._assert_download_call(dl_mock, Path(self.STAGE))
        conv_mock.assert_not_called()
        self.assertEqual(parent.mock_calls, [
            call.resolve_page(self.URL),
            call.download_danmaku(self.CID, self.PAGE, Path(self.STAGE), title=self.TITLE, progress=ANY),
            *self._expected_progress_calls(steps),
            call.send("result", filename=self.RAW_NAME),
        ])

    def test_missing_area_passes_cid_page_stage_title_and_orders_progress(self):
        self._verify_missing_area(self._case())

    def test_explicit_none_area_skips_convert(self):
        exc, req, parent, send, resolve_mock, dl_mock, conv_mock = self._case({"area": None})
        self.assertIsNone(exc)
        conv_mock.assert_not_called()
        self.assertEqual(_send_frames(send, "result"), [call("result", filename=self.RAW_NAME)])

    def test_multiple_progress_frames_keep_order_and_values(self):
        steps = [("阶段一", 0), ("阶段二", 37), ("阶段三", None)]
        exc, req, parent, send, resolve_mock, dl_mock, conv_mock = self._case(progress_steps=steps)
        self.assertIsNone(exc)
        self.assertEqual(
            send.call_args_list,
            [call("progress", text=t, percent=p) for t, p in steps]
            + [call("result", filename=self.RAW_NAME)],
        )
        self.assertEqual(parent.mock_calls[-1], call.send("result", filename=self.RAW_NAME))

    def test_valid_area_converts_path_and_sends_converted_filename(self):
        ass_name = "合成弹幕分集 · P7（弹幕）.ass"
        exc, req, parent, send, resolve_mock, dl_mock, conv_mock = self._case(
            {"area": 50}, convert_return=ass_name
        )
        self.assertIsNone(exc)
        self._assert_download_call(dl_mock, Path(self.STAGE))
        conv_mock.assert_called_once_with(Path(self.STAGE) / self.RAW_NAME, 50)
        self.assertIsInstance(conv_mock.call_args.args[0], Path)
        self.assertEqual(parent.mock_calls, [
            call.resolve_page(self.URL),
            call.download_danmaku(self.CID, self.PAGE, Path(self.STAGE), title=self.TITLE, progress=ANY),
            *self._expected_progress_calls([("正在下载弹幕…", 0), ("正在保存弹幕…", None)]),
            call.convert_danmaku(Path(self.STAGE) / self.RAW_NAME, 50),
            call.send("result", filename=ass_name),
        ])

    def test_real_convert_transforms_synthetic_xml_into_ass_in_temp_stage(self):
        TMP_BASE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="danmaku-real-", dir=str(TMP_BASE)) as tmp:
            stage = Path(tmp)
            xml_name = "raw.xml"
            xml_bytes = (
                '<?xml version="1.0" encoding="UTF-8"?><i>'
                '<d p="1.5,1,25,16777215,1,100,200,300">合成弹幕内容</d>'
                '</i>'
            ).encode("utf-8")

            with _sandbox() as (parent, send):
                resolve_mock = _attached(parent, "resolve_page", return_value=(self.PAGE, self.CID, self.TITLE))

                def write_xml(cid, page, stage_path, *, title, progress):
                    self.assertIsInstance(stage_path, Path)
                    (stage_path / xml_name).write_bytes(xml_bytes)
                    return xml_name

                _attached(parent, "download_danmaku", side_effect=write_xml)
                with patch.object(danmaku_download, "resolve_page", resolve_mock), \
                     patch.object(danmaku_download, "download_danmaku", parent.download_danmaku):
                    worker._run({
                        "operation": "download_danmaku",
                        "url": self.URL,
                        "stage": str(stage),
                        "area": 50,
                    })
                ass_path = stage / "raw.ass"
                self.assertTrue(ass_path.is_file())
                content = ass_path.read_text(encoding="utf-8-sig")
                self.assertIn("[Script Info]", content)
                self.assertIn("合成弹幕内容", content)
                self.assertEqual(send.call_args_list[-1], call.send("result", filename="raw.ass"))

        self.assertFalse(Path(tmp).exists())

    def test_real_convert_invalid_non_none_area_raises_and_emits_no_result(self):
        TMP_BASE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="danmaku-area-", dir=str(TMP_BASE)) as tmp:
            stage = Path(tmp)
            with _sandbox() as (parent, send):
                _attached(parent, "resolve_page", return_value=(self.PAGE, self.CID, self.TITLE))

                def write_xml(cid, page, stage_path, *, title, progress):
                    (stage_path / "raw.xml").write_bytes(b"<i></i>")
                    return "raw.xml"

                _attached(parent, "download_danmaku", side_effect=write_xml)
                with patch.object(danmaku_download, "resolve_page", parent.resolve_page), \
                     patch.object(danmaku_download, "download_danmaku", parent.download_danmaku):
                    with self.assertRaises(product_check.OutputError):
                        worker._run({
                            "operation": "download_danmaku",
                            "url": self.URL,
                            "stage": str(stage),
                            "area": 0,
                        })
                self.assertEqual(_send_frames(send, "result"), [])

    def test_resolve_error_propagates_without_download_or_frames(self):
        err = web_media.WebMediaError("合成分页解析失败")
        exc, req, parent, send, resolve_mock, dl_mock, conv_mock = self._case(resolve_error=err)
        self.assertIs(exc, err)
        dl_mock.assert_not_called()
        conv_mock.assert_not_called()
        send.assert_not_called()

    def test_download_error_after_progress_propagates_without_result_or_convert(self):
        err = web_media.WebMediaError("合成弹幕网络失败")
        steps = [("正在下载弹幕…", 0), ("正在拉取弹幕分片…", 45)]
        exc, req, parent, send, resolve_mock, dl_mock, conv_mock = self._case(
            {"area": 50}, download_error=err, progress_steps=steps
        )
        self.assertIs(exc, err)
        conv_mock.assert_not_called()
        self.assertEqual(_send_frames(send, "result"), [])
        self.assertEqual(
            send.call_args_list,
            [call("progress", text=t, percent=p) for t, p in steps],
        )

    def test_convert_error_propagates_without_result_frame(self):
        err = product_check.OutputError("没有可转换的普通弹幕")
        exc, req, parent, send, resolve_mock, dl_mock, conv_mock = self._case(
            {"area": 25}, convert_error=err
        )
        self.assertIs(exc, err)
        conv_mock.assert_called_once()
        self.assertEqual(_send_frames(send, "result"), [])


class CounterexampleAndBoundaryTests(unittest.TestCase):
    def _assert_naive_result_only(self, send_mock):
        # Naive assertion some tests use: "a result frame was emitted".
        assert _send_frames(send_mock, "result")

    def test_memory_mutants_pass_naive_check_but_fail_strict_contract(self):
        danmaku = DanmakuBehaviorTests("test_missing_area_passes_cid_page_stage_title_and_orders_progress")

        def swap_cid_page(src):
            old = "            cid,\n            page,"
            return src.replace(old, "            page,\n            cid,", 1)

        # 1) cid / page swapped: downloader still runs and result is sent.
        outcome = danmaku._case(mutator=swap_cid_page)
        self._assert_naive_result_only(outcome[3])
        self.assertEqual(outcome[5].call_args.args[0], danmaku.PAGE)  # wrong cid reached dl
        with self.assertRaises(AssertionError):
            danmaku._verify_missing_area(outcome)

        # 2) resolve_page reads wrong field: decoy URL used, result still sent.
        def read_wrong_url(src):
            old = 'danmaku_download.resolve_page(request["url"])'
            return src.replace(old, 'danmaku_download.resolve_page(request["alt_url"])', 1)

        outcome = danmaku._case({"alt_url": "https://example.invalid/decoy"}, mutator=read_wrong_url)
        self._assert_naive_result_only(outcome[3])
        with self.assertRaises(AssertionError):
            danmaku._verify_missing_area(outcome)

        # 3) area condition flipped: area=50 wrongly skips convert, still sends result.
        def flip_area_condition(src):
            old = 'if request.get("area") is not None:'
            return src.replace(old, 'if request.get("area") is None:', 1)

        outcome = danmaku._case({"area": 50}, mutator=flip_area_condition)
        self._assert_naive_result_only(outcome[3])
        self.assertEqual(_send_frames(outcome[3], "result"), [call("result", filename=danmaku.RAW_NAME)])
        with self.assertRaises(AssertionError):
            outcome[6].assert_called_once()  # strict convert expectation fails

        # 4) missing early return on expand_share: result emitted, then falls through.
        def drop_expand_return(src):
            old = 'send("result", expanded_url=expand(request["url"]))\n        return'
            return src.replace(old, 'send("result", expanded_url=expand(request["url"]))', 1)

        expand_case = ExpandShareBehaviorTests("test_success_passes_original_url_and_emits_one_result_then_returns")
        outcome = expand_case._case(mutator=drop_expand_return)
        self._assert_naive_result_only(outcome[3])  # result frame went out before fall-through
        with self.assertRaises(AssertionError):
            expand_case._verify_success(outcome, expand_case.TARGET)

    def test__run_propagates_exceptions_while_main_converts_them(self):
        with _sandbox() as (parent, send):
            payload = b'{"operation": "expand_share", "url": "https://example.invalid/x"}'
            fake_stdin = types.SimpleNamespace(buffer=io.BytesIO(payload))
            err = worker.UserError("合成用户可读错误")
            with patch.object(sys, "stdin", fake_stdin), \
                 patch.dict(os.environ, {"LUMA_CORE_UPDATE_DIR": ""}), \
                 patch.object(worker, "run", side_effect=err):
                worker.main()
            self.assertEqual(send.call_args_list[0].args[0], "ready")
            self.assertEqual(send.call_args_list[1], call.send("error", text="合成用户可读错误"))
            self.assertEqual(len(send.call_args_list), 2)

    def test_import_has_no_protocol_output_network_or_child_process_side_effects(self):
        code = r'''
import contextlib, io, socket, subprocess

def deny(*a, **kw):
    raise RuntimeError("blocked side effect during import")

socket.socket.connect = deny
socket.socket.connect_ex = deny
socket.create_connection = deny
subprocess.Popen._execute_child = deny
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    import link_downloader.worker as w
    import link_downloader.domestic_share as ds
assert buf.getvalue() == "", repr(buf.getvalue())
assert callable(w._run) and callable(w.main) and callable(ds.expand)
assert not hasattr(w, "expand")
print("IMPORT_SIDE_EFFECTS_OK")
'''
        env = dict(os.environ)
        env.update({
            "QT_QPA_PLATFORM": "offscreen",
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LUMA_CORE_UPDATE_DIR": "",
        })
        proc = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("IMPORT_SIDE_EFFECTS_OK", proc.stdout)
        self.assertFalse(hasattr(worker, "expand"))

    def test_mocks_and_module_globals_restored_after_success_and_failure(self):
        watched = [
            (worker, "send"),
            (worker, "SingleVideoDL"),
            (batch_quality, "constraint_for"),
            (domestic_share, "expand"),
            (web_media, "run"),
            (web_media, "open_public"),
            (douyin_series, "inspect"),
            (danmaku_download, "resolve_page"),
            (danmaku_download, "download_danmaku"),
            (danmaku_ass, "convert"),
            (socket, "create_connection"),
            (socket.socket, "connect"),
            (subprocess.Popen, "_execute_child"),
        ]
        before = {(obj, attr): getattr(obj, attr) for obj, attr in watched}
        dm = DanmakuBehaviorTests("test_missing_area_passes_cid_page_stage_title_and_orders_progress")
        dm._case()
        dm._case(resolve_error=RuntimeError("synthetic"))
        ex = ExpandShareBehaviorTests("test_success_passes_original_url_and_emits_one_result_then_returns")
        ex._case()
        ex._case(expand_error=RuntimeError("synthetic"))
        for (obj, attr), original in before.items():
            self.assertIs(getattr(obj, attr), original, f"{obj}.{attr}")


if __name__ == "__main__":
    unittest.main()
