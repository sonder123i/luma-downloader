"""Fixed-layout EPUB 3.3 writer and semantic verifier (M03).

- mimetype is the first ZIP entry, stored uncompressed, exact bytes.
- OPF package 3.0, dc:identifier (urn:uuid deterministic), dc:title, dc:language,
  dcterms:modified, manifest, spine with page-progression-direction, nav XHTML.
- Every page has its own XHTML with width/height viewport matching the image.
- Reading direction is expressed via spine page-progression-direction and
  never by reversing page order or images.
- Only local verified images are embedded; zero external links or scripts.
"""

from __future__ import annotations

import hashlib
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from .cbz import verify_image_unchanged
from .errors import ARCHIVE_CHECK_FAILED, ComicError
from .model import ComicChapter

CONTAINER_XML = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
XHTML_NS = "http://www.w3.org/1999/xhtml"
EPUB_NS = "http://www.idpf.org/2007/ops"


def build_epub_structure(chapters: list[ComicChapter], *, title: str, language: str = "zh",
                         direction: str = "ltr", author: str = "",
                         modified: str = "2024-01-01T00:00:00Z") -> dict:
    """Compute deterministic OPF/nav/page manifest for a given ordered chapter list."""
    direction = "rtl" if direction == "rtl" else "ltr"
    language = language.strip() or "zh"
    seed = "|".join([
        title, direction, language,
        ",".join([f"{c.group_id}/{c.chapter_id}:{','.join(p.sha256 for p in sorted(c.pages, key=lambda p: p.ordinal))}" for c in chapters]),
    ])
    uid = str(uuid.uuid5(uuid.NAMESPACE_URL, "luma-comic-epub:" + seed))

    # Cover = first page of first chapter (or first valid page).
    cover_path = None
    cover_ext = ".jpg"
    manifest_items = []
    manifest_items.append('    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
    spine_items = []
    nav_lis = []
    pages_meta = []

    for c_idx, ch in enumerate(chapters, start=1):
        ordered_pages = sorted(ch.pages, key=lambda p: p.ordinal)
        if not ordered_pages:
            raise ComicError("empty_pages", f"章节「{ch.title}」没有图片，不能导出 EPUB。")
        page_hrefs = []
        sub_lis = []
        for p_idx, page in enumerate(ordered_pages, start=1):
            verify_image_unchanged(page)
            seq = len(pages_meta) + 1
            img_href = f"images/p{seq:05d}{page.ext}"
            page_href = f"pages/p{seq:05d}.xhtml"
            page_id = f"page-{seq}"
            img_id = f"img-{seq}"
            img_props = ""
            if cover_path is None:
                cover_path = img_href
                cover_ext = page.ext
                img_props = ' properties="cover-image"'
            manifest_items.append(
                f'    <item id="{img_id}" href="{img_href}" media-type="{page_mime(page.ext)}"{img_props}/>'
            )
            manifest_items.append(
                f'    <item id="{page_id}" href="{page_href}" media-type="application/xhtml+xml"/>'
            )
            spine_items.append(f'      <itemref idref="{page_id}"/>')
            pages_meta.append((page, img_href, page_href))
            page_hrefs.append(page_href)
            sub_lis.append(
                f'          <li><a href="{page_href}">{escape(ch.title)} · 第 {p_idx} 页</a></li>'
            )
        ch_first_href = page_hrefs[0]
        nav_lis.append(
            f'        <li><a href="{ch_first_href}">{escape(ch.title)}</a>\n'
            f'          <ol>\n' + "\n".join(sub_lis) + "\n          </ol>\n        </li>"
        )

    meta_items = []
    # Cover image relationship is expressed via manifest properties="cover-image" (EPUB 3.3).

    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        f'<package xmlns="{OPF_NS}" xmlns:dc="{DC_NS}" version="3.0" unique-identifier="bookid" xml:lang="{escape(language)}" dir="{direction}">',
        '  <metadata>',
        f'    <dc:identifier id="bookid">urn:uuid:{uid}</dc:identifier>',
        f'    <dc:title>{escape(title)}</dc:title>',
        f'    <dc:language>{escape(language)}</dc:language>',
    ]
    if author:
        lines.append(f'    <dc:creator>{escape(author)}</dc:creator>')
    lines.extend([
        f'    <meta property="dcterms:modified">{escape(modified)}</meta>',
        '    <meta property="rendition:layout">pre-paginated</meta>',
        '    <meta property="rendition:orientation">auto</meta>',
        '    <meta property="rendition:spread">none</meta>',
        *meta_items,
        '  </metadata>',
        '  <manifest>',
        *manifest_items,
        '  </manifest>',
        f'  <spine page-progression-direction="{direction}">',
        *spine_items,
        '  </spine>',
        '</package>',
        '',
    ])
    opf_xml = "\n".join(lines)

    nav_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<html xmlns="{XHTML_NS}" xmlns:epub="{EPUB_NS}" xml:lang="{escape(language)}" lang="{escape(language)}">\n'
        '  <head>\n'
        f'    <title>{escape(title)} · 目录</title>\n'
        '    <meta charset="utf-8"/>\n'
        '  </head>\n'
        '  <body>\n'
        '    <nav epub:type="toc" id="toc" role="doc-toc">\n'
        f'      <h1>{escape(title)}</h1>\n'
        '      <ol>\n'
        + "\n".join(nav_lis) +
        '\n      </ol>\n'
        '    </nav>\n'
        '  </body>\n'
        '</html>\n'
    )

    page_docs = {}
    for page, img_href, page_href in pages_meta:
        w, h = page.width, page.height
        alt = f"第 {len(page_docs) + 1} 页"
        xhtml = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            f'<html xmlns="{XHTML_NS}" xml:lang="{escape(language)}" lang="{escape(language)}">\n'
            '  <head>\n'
            f'    <title>{escape(title)} · {alt}</title>\n'
            '    <meta charset="utf-8"/>\n'
            f'    <meta name="viewport" content="width={w}, height={h}"/>\n'
            '    <style type="text/css">\n'
            '      html, body { margin: 0; padding: 0; width: 100%; height: 100%; background: #000; }\n'
            '      body { text-align: center; }\n'
            f'      img {{ width: {w}px; height: {h}px; max-width: 100%; max-height: 100%; display: block; margin: 0 auto; object-fit: contain; }}\n'
            '    </style>\n'
            '  </head>\n'
            '  <body>\n'
            f'    <img src="../{escape(img_href)}" width="{w}" height="{h}" alt="{escape(alt)}"/>\n'
            '  </body>\n'
            '</html>\n'
        )
        page_docs[page_href] = xhtml.encode("utf-8")

    return {
        "opf": opf_xml.encode("utf-8"),
        "nav": nav_xhtml.encode("utf-8"),
        "pages": page_docs,
        "uid": uid,
        "direction": direction,
        "cover": cover_path,
    }


def page_mime(ext: str) -> str:
    return "image/png" if ext.lower() == ".png" else "image/jpeg"


def write_epub(chapters: list[ComicChapter], stage_path: str | os.PathLike[str], *,
               title: str, language: str = "zh", direction: str = "ltr", author: str = "",
               cancel_check=None, progress=None) -> dict:
    if not chapters:
        raise ComicError("empty_selection", "未选择任何章节。")
    stage = Path(stage_path)
    if stage.exists():
        raise ComicError(ARCHIVE_CHECK_FAILED, "内部暂存目标已存在，拒绝覆盖。")
    struct_data = build_epub_structure(chapters, title=title, language=language,
                                       direction=direction, author=author)
    total_pages = len(struct_data["pages"])
    try:
        with stage.open("xb") as raw:
            with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
                mt = zipfile.ZipInfo("mimetype", date_time=(2024, 1, 1, 0, 0, 0))
                mt.compress_type = zipfile.ZIP_STORED
                mt.external_attr = 0o600 << 16
                mt.extra = b""
                zf.writestr(mt, b"application/epub+zip")
                zf.writestr("META-INF/container.xml", CONTAINER_XML.encode("utf-8"))
                zf.writestr("OEBPS/content.opf", struct_data["opf"])
                zf.writestr("OEBPS/nav.xhtml", struct_data["nav"])
                idx = 0
                for href, content in struct_data["pages"].items():
                    idx += 1
                    if cancel_check is not None and cancel_check():
                        raise ComicError("cancelled", "导出已取消，已保留已完成成品。")
                    zf.writestr(f"OEBPS/{href}", content)
                    if progress is not None:
                        progress(idx, total_pages, 0)
                # Images streamed from disk in exact page order
                for page, img_href, _page_href in struct_data_pages(chapters):
                    verify_image_unchanged(page)
                    info = zipfile.ZipInfo(f"OEBPS/{img_href}", date_time=(2024, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_STORED
                    info.external_attr = 0o600 << 16
                    with Path(page.file_path).open("rb") as src, zf.open(info, "w", force_zip64=True) as dst:
                        while True:
                            block = src.read(128 * 1024)
                            if not block:
                                break
                            dst.write(block)
    except ComicError:
        stage.unlink(missing_ok=True)
        raise
    except OSError as exc:
        stage.unlink(missing_ok=True)
        raise ComicError(ARCHIVE_CHECK_FAILED, f"写入 EPUB 失败（空间或权限问题）：{exc.strerror or ''}".strip()) from exc

    return verify_epub(stage, expected_chapters=chapters, direction=direction)


def struct_data_pages(chapters: list[ComicChapter]):
    seq = 0
    for ch in chapters:
        for page in sorted(ch.pages, key=lambda p: p.ordinal):
            seq += 1
            yield page, f"images/p{seq:05d}{page.ext}", f"pages/p{seq:05d}.xhtml"


def verify_epub(epub_path: str | os.PathLike[str], *,
                expected_chapters: list[ComicChapter] | None = None,
                direction: str | None = None) -> dict:
    """Reopen EPUB and verify OPF, nav, spine, references and image digests."""
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            infos = zf.infolist()
            if not infos or infos[0].filename != "mimetype":
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 首个条目不是 mimetype。")
            if infos[0].compress_type != zipfile.ZIP_STORED or infos[0].extra:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB mimetype 必须未压缩且不带附加字段。")
            if zf.read("mimetype") != b"application/epub+zip":
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB mimetype 内容不正确。")
            if zf.testzip() is not None:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 条目 CRC 校验失败。")
            names = {i.filename for i in infos}
            for name in names:
                pure = PurePosixPath(name)
                if name.startswith("/") or "\\" in name or ".." in pure.parts:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 内存在不安全路径。")
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile = container.find(".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile")
            if rootfile is None or rootfile.attrib.get("full-path") not in names:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB container.xml 指向缺失文件。")
            opf_path = rootfile.attrib["full-path"]
            opf_base = PurePosixPath(opf_path).parent

            def opf_rel(href: str) -> str:
                return str((opf_base / PurePosixPath(href)))

            opf = ET.fromstring(zf.read(opf_path))
            for tag in ("identifier", "title", "language"):
                if opf.find(f".//{{{DC_NS}}}{tag}") is None:
                    raise ComicError(ARCHIVE_CHECK_FAILED, f"EPUB 缺少 dc:{tag}。")
            for m_el in opf.findall(f"{{{OPF_NS}}}metadata/{{{OPF_NS}}}meta"):
                if "name" in m_el.attrib or "content" in m_el.attrib:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 3 metadata 不得使用 EPUB 2 的 name/content 属性。")
            if opf.find(f".//{{{OPF_NS}}}meta[@property='dcterms:modified']") is None:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 缺少 dcterms:modified。")

            manifest = {}
            for item in opf.findall(f"{{{OPF_NS}}}manifest/{{{OPF_NS}}}item"):
                item_id = item.attrib.get("id", "")
                href = item.attrib.get("href", "")
                if item_id in manifest:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB manifest id 重复。")
                if href.startswith(("http://", "https://", "//", "javascript:")):
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 包含外部或脚本引用。")
                full = opf_rel(href)
                if full not in names:
                    raise ComicError(ARCHIVE_CHECK_FAILED, f"EPUB manifest 引用了缺失文件 {href}。")
                manifest[item_id] = (full, item.attrib.get("media-type", ""), item.attrib)

            spine = opf.find(f"{{{OPF_NS}}}spine")
            if spine is None:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 缺少 spine。")
            spine_dir = spine.attrib.get("page-progression-direction", "ltr")
            if spine_dir not in ("ltr", "rtl"):
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB spine 阅读方向无效。")
            if direction is not None and spine_dir != direction:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 阅读方向与计划不一致。")

            nav_items = [m for m in manifest.values() if "nav" in m[2].get("properties", "").split()]
            if len(nav_items) != 1:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 缺少唯一的导航文档。")
            nav_root = ET.fromstring(zf.read(nav_items[0][0]))
            nav_links = [a.attrib.get("href", "") for a in nav_root.iter(f"{{{XHTML_NS}}}a")]
            if not nav_links:
                raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 目录导航为空。")

            page_images: list[tuple[str, str]] = []
            for ref in spine.findall(f"{{{OPF_NS}}}itemref"):
                iid = ref.attrib.get("idref", "")
                if iid not in manifest:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB spine 引用了未声明的项目。")
                xhtml_path, mtype, _ = manifest[iid]
                if "html" not in mtype:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB spine 引用的不是 XHTML。")
                xroot = ET.fromstring(zf.read(xhtml_path))
                metas = [m for m in xroot.iter(f"{{{XHTML_NS}}}meta") if m.attrib.get("name") == "viewport"]
                imgs = list(xroot.iter(f"{{{XHTML_NS}}}img"))
                if not metas or len(imgs) != 1:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 页面缺少 viewport 或唯一图片。")
                src = imgs[0].attrib.get("src", "")
                xdir = PurePosixPath(xhtml_path).parent
                import posixpath
                img_full = posixpath.normpath(posixpath.join(posixpath.dirname(xhtml_path), src))
                if img_full not in names:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 页面引用的图片缺失。")
                data = zf.read(img_full)
                h = hashlib.sha256(data).hexdigest()
                page_images.append((src, h))

            # Verify all nav link targets exist
            for href in nav_links:
                if href.startswith(("http:", "https:", "javascript:")):
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 目录包含外部链接。")
                import posixpath
                target_name = posixpath.normpath(posixpath.join(posixpath.dirname(nav_items[0][0]), href.split("#")[0]))
                # Normalise any './'
                parts = []
                for part in PurePosixPath(target_name).parts:
                    if part != ".":
                        parts.append(part)
                if "/".join(parts) not in names:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 目录跳转目标缺失。")

            if expected_chapters is not None:
                exp_digests = [p.sha256 for ch in expected_chapters for p in sorted(ch.pages, key=lambda p: p.ordinal)]
                got_digests = [d for _s, d in page_images]
                if got_digests != exp_digests:
                    raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 书脊页序或图片摘要与输入不一致。")

            return {
                "ok": True,
                "format": "epub",
                "pageCount": len(page_images),
                "pageDigests": [d for _s, d in page_images],
                "direction": spine_dir,
                "navLinks": len(nav_links),
                "fileSha256": _file_sha256(Path(epub_path)),
                "bytes": Path(epub_path).stat().st_size,
            }
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise ComicError(ARCHIVE_CHECK_FAILED, "EPUB 文件损坏或结构不完整。") from exc


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            block = f.read(256 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()
