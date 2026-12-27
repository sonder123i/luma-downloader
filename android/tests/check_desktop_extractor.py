"""Offline parity of installed and APK-packaged yt-dlp, including real format normalization."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from zipfile import ZipFile

root = Path(__file__).resolve().parents[2]
archive = root / "android/build/generated/webEngine/assets/extractor.pyz"
if len(sys.argv)==1:
    with tempfile.TemporaryDirectory(dir=root/".tmp") as tmp:
        results=[]
        for variant in ["desktop", str(archive)]:
            output=subprocess.check_output([sys.executable,"-B",__file__,variant], cwd=tmp,timeout=45)
            results.append(json.loads(output))
        assert results[0]==results[1]
        print("PASS Windows and Android yt-dlp format contract",results[0][0])
else:
    if sys.argv[1]!="desktop":
        sys.path.insert(0,sys.argv[1])
        with ZipFile(archive) as z:
            assert z.read("__main__.py")== (root / "android/engine/extract.py").read_bytes()
    import yt_dlp
    import yt_dlp_ejs.yt.solver as solver
    assert solver.core() and solver.lib()
    select=runpy.run_path(str(root/"android/engine/extract.py"))["select"]
    rows = runpy.run_path(str(root/"android/engine/extract.py"))["playlist_rows"]
    video = dict(ie_key="Youtube", id="abcdefghijk", title="A   B")
    bad = [dict(video, **change) for change in [
        dict(id="bad-url"), dict(ie_key="Generic"), dict(availability="private"),
        dict(live_status="is_live"), dict(live_status="is_upcoming")]]
    assert not rows(dict(_type="playlist", entries=bad))
    assert not rows(dict(_type="video", entries=[video]))
    assert rows(dict(_type="playlist", entries=[video, video])) == [dict(id=video["id"], title="A B")]
    assert len(rows(dict(_type="playlist", entries=(dict(video, id=f"{i:011d}") for i in range(30))))) == 20
    with yt_dlp.YoutubeDL(dict(quiet=True, cachedir=False, allowed_extractors=["^youtube:tab$"])) as tabs:
        assert set(tabs._ies) == {"YoutubeTab"}, set(tabs._ies)
        assert tabs._ies["YoutubeTab"].suitable("https://www.youtube.com/playlist?list=PL" + "a" * 32)
    source=dict(id="sample",title="test",extractor_key="Youtube",extractor="youtube")
    fmt=dict(url="https://media.example.org/movie.mp4",vcodec="avc1",acodec="mp4a",height=720)
    with yt_dlp.YoutubeDL(dict(quiet=True, noplaylist=True, cachedir=False,
            allowed_extractors=["^youtube$","^vimeo$","^dailymotion$"])) as engine:
        assert set(engine._ies)=={"Youtube","Vimeo","Dailymotion"}
        info=engine.process_video_result(dict(source,formats=[fmt.copy()]), download=False)
    choices=select(info)
    assert choices==[dict(url=fmt["url"],height=720)]
    video=dict(info["formats"][0],acodec="none",height=1080)
    audio=dict(video,url="https://media.example.org/audio.m4a",vcodec="none",acodec="mp4a.40.2",ext="m4a")
    for key in ("Youtube","Vimeo","Dailymotion"):
        assert select(dict(info,extractor_key=key,formats=[audio,video]))==[
            dict(url=video["url"],height=1080,audio=audio["url"])]
    for bad in (dict(has_drm=True),dict(acodec="opus"),dict(protocol="http")):
        assert not select(dict(info,formats=[dict(audio,**bad),video]))
    for key in ("Youtube","Vimeo","Dailymotion"):
        assert select(dict(info,extractor_key=key))==choices
    for changes in (dict(has_drm=True),dict(is_live=True),dict(_type="playlist"),dict(extractor_key="Generic")):
        assert not select(dict(info,**changes))
    for changes in (dict(has_drm=True),dict(acodec="none"),dict(vcodec="none"),
                    dict(protocol="m3u8_native"),dict(url="http://media.example.org/movie.mp4")):
        assert not select(dict(info,formats=[dict(info["formats"][0],**changes)]))
    print(json.dumps([yt_dlp.version.__version__,choices]))
