"""Offline FastMp4 roundtrip and fail-closed checks. Requires JDK and ffmpeg."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import struct
import subprocess
import sys

tests = Path(__file__).resolve().parent
source = tests.parent / "src/app/link/mobile/FastMp4.java"


def run(*args):
    subprocess.run(args, timeout=30, check=True)


with TemporaryDirectory() as folder:
    root = Path(folder)
    harness = root / "MuxCheck.java"
    harness.write_text("""
package app.link.mobile;
import java.io.*;
import java.nio.file.*;
public class MuxCheck {
    public static void main(String[] args) throws Exception {
        File v=new File(args[0]), a=new File(args[1]), out=new File(args[2]);
        try {
            FastMp4.write(v,a,out,()->true,null);
            throw new AssertionError("ignored cancellation");
        } catch (InterruptedIOException expected) {}
        File shortFile=new File(out.getParentFile(),"truncated.mp4");
        byte[] bytes=Files.readAllBytes(v.toPath());
        Files.write(shortFile.toPath(),java.util.Arrays.copyOf(bytes,bytes.length/2));
        try {
            FastMp4.write(shortFile,a,out,()->false,null);
            throw new AssertionError("accepted truncated input");
        } catch (FastMp4.Unsupported expected) {}
        if(out.exists())throw new AssertionError("premature output");
        FastMp4.write(v,a,out,()->false,null);
        ByteArrayOutputStream sink=new ByteArrayOutputStream();
        long[] result=FastMp4.writeTo(v,a,sink,()->false,null);
        if(result[2]!=out.length() || !java.util.Arrays.equals(sink.toByteArray(),Files.readAllBytes(out.toPath())))
            throw new AssertionError("direct mux changed bytes");
        if(v.getName().startsWith("fragmented")) {
            sink.reset();
            long[] live=FastMp4.stream(v,a,sink,v::length,()->false);
            if(live[2]!=sink.size())throw new AssertionError("incorrect output size");
            Files.write(Path.of(out+".live.mp4"),sink.toByteArray());
            try {
                FastMp4.stream(v,a,sink,()->0,()->true);
                throw new AssertionError("ignored prefix cancellation");
            } catch(InterruptedIOException expected) {}
        }
    }
}
""", encoding="utf-8")
    run("javac", "-J-Xmx256m", "-encoding", "UTF-8", "-d", root, source, harness)
    for mode in ("flat", "fragmented"):
        flags = [] if mode == "flat" else ["-movflags", "+empty_moov+default_base_moof+frag_keyframe", "-frag_duration", "1000000"]
        video, audio, output = [root / (mode + suffix) for suffix in ("-v.mp4", "-a.m4a", ".mp4")]
        gen = ("ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i")
        run(*gen, "testsrc2=size=160x90:rate=25:duration=3", "-c:v", "libx264", "-threads", "1", "-g", "25", *flags, video)
        run(*gen, "anoisesrc=r=48000:d=3:a=0.01:seed=13", "-c:a", "aac", *flags, audio)
        run("java", "-Xmx192m", "-cp", root, "app.link.mobile.MuxCheck", video, audio, output)
        if mode == "flat":
            run(sys.executable, "-B", tests / "check_mux.py", video, audio, output)
        else:
            # FFmpeg emits a full last AAC frame for fMP4, but discards the 384
            # padding samples in flat MP4. Check every packet and the declared PCM.
            def packets(path, kind):
                raw = subprocess.check_output([
                    "ffprobe", "-v", "error", "-select_streams", kind, "-show_packets",
                    "-show_data_hash", "sha256", "-show_entries", "packet=pts,dts,duration,data_hash",
                    "-of", "json", path], timeout=15)
                return [(p["pts"], p["dts"], p["duration"], p["data_hash"])
                        for p in json.loads(raw)["packets"]]

            for kind, path in [("v", video), ("a", audio)]:
                expected = packets(path, kind)
                assert expected and expected == packets(output, kind)
            end = expected[-1][0] + expected[-1][2]
            assert end == 144000 + 1024

            def pcm(path):
                return subprocess.check_output([
                    "ffmpeg", "-v", "error", "-i", path, "-map", "0:a",
                    "-f", "s16le", "-"], timeout=15)

            original, merged = pcm(audio), pcm(output)
            assert merged[:end*2] == original[:end*2] and len(merged) >= end*2
            assert max(len(merged), len(original)) <= (end + 384)*2
            # Simulate DASH init segments with an open edit for B-frame delay.
            # Fragment offsets are relative to moof. Drop stale absolute mfra offsets.
            for path, kind in [(video, "v"), (audio, "a")]:
                data = bytearray(path.read_bytes())
                if b"mfra" in data:
                    del data[data.index(b"mfra") - 4:]
                assert b"edts" not in data
                first = packets(path, kind)[0]
                edit = struct.pack(">I4sI4sIIIII", 36, b"edts", 28, b"elst",
                                   0, 1, 0, first[0] - first[1], 65536)
                for box in [b"moov", b"trak"]:
                    pos = data.index(box) - 4
                    size, = struct.unpack_from(">I", data, pos)
                    struct.pack_into(">I", data, pos, size + len(edit))
                pos = data.index(b"mdia") - 4
                data[pos:pos] = edit
                path.write_bytes(data)
            edited = root / "edited.mp4"
            run("java", "-Xmx192m", "-cp", root, "app.link.mobile.MuxCheck", video, audio, edited)
            for kind, path in [("v", video), ("a", audio)]:
                assert packets(path, kind) == packets(edited, kind)
                assert packets(path, kind) == packets(str(edited) + ".live.mp4", kind)
        print("PASS", mode)
