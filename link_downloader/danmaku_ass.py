"""Render previously validated Bilibili XML into bounded ASS lanes."""
from pathlib import Path
import math
import xml.etree.ElementTree as ET
from .danmaku_download import _DTD, _decode
from .product_check import OutputError

AREAS=(10,25,50,75,100)
HEADER="""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,36,&H00FFFFFF,&H00FFFFFF,&H00000000,&H60000000,0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def stamp(t):
    cs=round(t*100)
    return f"{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}"


def convert(path, area):
    if type(area) is not int or area not in AREAS:
        raise OutputError("弹幕范围无效。")
    path=Path(path)
    xml_text=_decode(path.read_bytes())
    if _DTD.search(xml_text):
        raise OutputError("弹幕文件包含不允许的声明。")
    root=ET.fromstring(xml_text)
    rows=[]
    for node in root.findall("d"):
        try:
            fields=node.get("p","").split(",")
            start,mode,rgb=float(fields[0]),int(fields[1]),int(fields[3])
        except (ValueError,IndexError):
            continue
        if not math.isfinite(start) or not 0<=start<35990 or mode not in range(1,7):
            continue
        text=" ".join((node.text or "").split()).translate(str.maketrans("\\{}","＼｛｝"))[:200]
        if text:
            rows.append((start,mode,rgb & 0xffffff,text))
    if not rows:
        raise OutputError("没有可转换的普通弹幕，请选择原始 XML。")
    lanes=[0.]*(1080*area//100//54)
    target=path.with_suffix(".ass")
    with target.open("x",encoding="utf-8-sig") as out:
        out.write(HEADER)
        for start,mode,rgb,text in sorted(rows,key=lambda r:r[0]):
            order=range(len(lanes)-1,-1,-1) if mode==4 else range(len(lanes))
            index=min(order,key=lanes.__getitem__)
            y=index*54+4
            end=start+(4 if mode in (4,5) else 8)
            lanes[index]=end
            if mode in (4,5):
                position=rf"\an8\pos(960,{y})"
            else:
                a,b=1920,-42*len(text)
                if mode==6:
                    a,b=b,a
                position=rf"\move({a},{y},{b},{y})"
            color=f"{rgb&255:02X}{rgb>>8&255:02X}{rgb>>16:02X}"
            out.write(f"Dialogue: 0,{stamp(start)},{stamp(end)},Default,,0,0,0,,{{{position}\\c&H{color}&}}{text}\n")
    return target.name
