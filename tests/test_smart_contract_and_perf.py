"""Shared Python smart-library-v1 contract test and scale performance benchmark.

Run performance benchmark explicitly via scripts or env SL_PERF=1; the normal
unit test runs a small 1,000-item smoke benchmark and the JVM contract suite.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path

from link_downloader.smartlib.dedup import DedupEngine
from link_downloader.smartlib.identity import resource_identity
from link_downloader.smartlib.ingest import Ingester
from link_downloader.smartlib.model import ResourceQuery
from link_downloader.smartlib.store import SmartLibraryStore
from link_downloader.smartlib.templates import plan_relative

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "contracts" / "smart-library-v1.json"
PERF_TMP = ROOT / ".tmp" / "smart-library" / "perf"


def run_jvm_checks() -> str:
    src = ROOT / "android" / "src" / "app" / "link" / "mobile"
    tests = ROOT / "android" / "tests"
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="sl-jvm-") as td:
        work = Path(td)
        classes = work / "classes"
        classes.mkdir()
        files = [
            src / "MiniJson.java", src / "SmartLibraryContract.java", src / "SmartLibraryIndex.java",
            tests / "SmartLibraryChecks.java",
        ]
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(classes), *map(str, files)], check=True, timeout=120)
        out = subprocess.run(
            ["java", "-Xmx256m", "-XX:ReservedCodeCacheSize=48m", "-XX:+UseSerialGC", "-Duser.timezone=Asia/Shanghai",
             "-cp", str(classes), "app.link.mobile.SmartLibraryChecks", str(FIXTURE), str(work / "run")],
            check=True, timeout=60, capture_output=True, text=True, encoding="utf-8",
        )
        return out.stdout.strip()


def run_benchmark_scales(scales=(100, 1000, 10000, 50000)) -> dict:
    PERF_TMP.mkdir(parents=True, exist_ok=True)
    results = {}
    try:
        import psutil
        proc = psutil.Process()
        rss_fn = lambda: int(proc.memory_info().rss)
    except ImportError:
        rss_fn = lambda: 0

    for n in scales:
        td = PERF_TMP / f"n{n}"
        db_file = td / "bench.sqlite3"
        # Clean only our own isolated benchmark directory files.
        for suffix in ("", "-wal", "-shm"):
            f = Path(str(db_file) + suffix)
            if f.exists():
                f.unlink()
        td.mkdir(parents=True, exist_ok=True)
        rss_start = rss_fn()
        t0 = time.perf_counter()
        store = SmartLibraryStore(db_file)
        t_open_ms = (time.perf_counter() - t0) * 1000

        # Direct SQL bulk insert for scale synthesis (avoids 50k individual fsync transactions
        # and never writes 50k fake files on disk); baseline stamps not touched.
        t1 = time.perf_counter()
        db = store.conn
        db.execute("BEGIN IMMEDIATE")
        types = ["video", "audio", "image", "comic", "pan", "file"]
        srcs = ["bilibili", "douyin", "youtube", "mangadex", "pan123", "web"]
        authors = [f"作者{i % 500}" for i in range(500)]
        for i in range(n):
            ct = types[i % len(types)]
            src = srcs[i % len(srcs)]
            wid_n = i // 4  # 4 items per work -> multi-item aggregation test
            ident = resource_identity(source_id=src, work_key=f"{src}:{wid_n}", item_key=f"p:{i % 4 + 1}",
                                      content_type=ct, title=f"作品 {wid_n} 第{i % 4 + 1}集 独特词{i}",
                                      work_title=f"系列作品 {wid_n}", author=authors[i % len(authors)])
            ts = 1700000000 + i * 60
            if db.execute("SELECT 1 FROM works WHERE work_id=?", (ident["workId"],)).fetchone() is None:
                db.execute(
                    "INSERT INTO works(work_id,source_id,work_key,title,author,collection_id,collection_title,content_type,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (ident["workId"], src, f"{src}:{wid_n}", f"系列作品 {wid_n}", ident["author"], f"C{i % 300}", f"合集{i % 300}", ct, ts, ts),
                )
            db.execute(
                """INSERT INTO resources(resource_id,work_id,source_id,item_key,content_type,title,work_title,author,
                   ordinal,created_at,updated_at,downloaded_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ident["resourceId"], ident["workId"], src, ident["itemKey"], ct, ident["title"],
                 ident["workTitle"], ident["author"], i % 4 + 1, ts, ts, ts),
            )
            # Half have a verified ok artifact with a path (existing files for first 20 only);
            # remaining are missing -> realistic status filter workload.
            st = "ok" if i < 20 or i % 3 != 0 else "missing"
            art_id = f"art-{i}"
            db.execute(
                """INSERT INTO artifacts(artifact_id,resource_id,variant_key,locator,format_name,size,quality_rank,file_state,integrity,published,verified,completed_at)
                   VALUES(?,?,?,?,?,?,?,?,?,1,1,?)""",
                (art_id, ident["resourceId"], f"v-{i % 3}", f"/synthetic/{src}/file_{i}.mp4", "mp4", (i % 200 + 1) * 1024 * 1024, 1080000, st, "verified", ts),
            )
            if i % 10 == 0:
                db.execute("INSERT INTO tags VALUES(?,?)", (ident["resourceId"], f"标签{i % 100}"))
        # Backfill derived trigger counters in one pass (for raw bulk SQL generator)
        # and rebuild FTS index once rather than per-row trigger FTS maintenance.
        db.execute("UPDATE works SET item_count=(SELECT COUNT(*) FROM resources WHERE work_id=works.work_id), max_dl=(SELECT MAX(downloaded_at) FROM resources WHERE work_id=works.work_id)")
        db.execute("UPDATE works SET ok_count=(SELECT COUNT(DISTINCT a.resource_id) FROM resources r CROSS JOIN artifacts a ON a.resource_id=r.resource_id WHERE r.work_id=works.work_id AND a.file_state IN ('ok','moved') AND a.published=1)")
        db.execute("INSERT INTO resources_fts(resources_fts) VALUES('rebuild')")
        db.execute("UPDATE resources SET issue_count=(SELECT COUNT(*) FROM artifacts a WHERE a.resource_id=resources.resource_id AND (a.file_state NOT IN ('ok','moved','unchecked') OR a.integrity IN ('checksum_mismatch','corrupt') OR a.ownership_ok=0))")
        db.execute("COMMIT")
        t_ingest_s = time.perf_counter() - t1
        db_size_mb = db_file.stat().st_size / (1024 * 1024)

        # Reopen fresh connection (measures real open time on populated DB).
        store.close()
        t2 = time.perf_counter()
        store = SmartLibraryStore(db_file)
        t_reopen_ms = (time.perf_counter() - t2) * 1000

        def bench(fn, repeat=5):
            times = []
            for _ in range(repeat):
                a = time.perf_counter()
                fn()
                times.append((time.perf_counter() - a) * 1000)
            return round(min(times), 2), round(sorted(times)[len(times) // 2], 2)

        r_first_min, r_first_med = bench(lambda: store.query(ResourceQuery(limit=60)))
        r_search_min, r_search_med = bench(lambda: store.query(ResourceQuery(query=f"独特词{n // 2}", limit=60)))
        r_search_cn_min, r_search_cn_med = bench(lambda: store.query(ResourceQuery(query=f"作者{n % 500}", category="video", limit=60)))
        r_issues_min, r_issues_med = bench(lambda: store.query(ResourceQuery(category="issues", limit=60)))
        r_sort_min, r_sort_med = bench(lambda: store.query(ResourceQuery(sort="size_desc", limit=60)))
        r_group_min, r_group_med = bench(lambda: store.group_by("work", limit=60))

        # Pre-download dedup on a 1000-item collection
        de = DedupEngine(store)
        cand_list = [{"sourceId": srcs[i % len(srcs)], "workKey": f"W{i // 4}", "part": i % 4 + 1, "contentType": "video"}
                     for i in range(1000)]
        t3 = time.perf_counter()
        chk = de.check_collection(cand_list)
        t_dedup_ms = (time.perf_counter() - t3) * 1000

        results[str(n)] = {
            "openEmptyMs": round(t_open_ms, 1),
            "bulkIngestSec": round(t_ingest_s, 3),
            "reopenMs": round(t_reopen_ms, 1),
            "firstPage60Ms": {"min": r_first_min, "median": r_first_med},
            "keywordSearchMs": {"min": r_search_min, "median": r_search_med},
            "searchPlusCategoryMs": {"min": r_search_cn_min, "median": r_search_cn_med},
            "issuesFilterMs": {"min": r_issues_min, "median": r_issues_med},
            "sortBySizeMs": {"min": r_sort_min, "median": r_sort_med},
            "groupByWorkMs": {"min": r_group_min, "median": r_group_med},
            "dedup1000ItemsMs": round(t_dedup_ms, 2),
            "dbSizeMB": round(db_size_mb, 2),
            "rssDeltaMB": round((rss_fn() - rss_start) / (1024 * 1024), 2),
        }
        store.close()
        # Remove benchmark db files to keep .tmp small after measurement (keep summary json in build).
        for suffix in ("", "-wal", "-shm"):
            f = Path(str(db_file) + suffix)
            if f.exists():
                f.unlink()
        try:
            td.rmdir()
        except OSError:
            pass
    return results


class SmartContractTests(unittest.TestCase):
    def test_python_matches_shared_fixture(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(data["contract"], "smart-library-v1")
        for c in data["identityCases"]:
            got = resource_identity(**c["input"])
            self.assertEqual(got["resourceId"], c["resourceId"], c["caseId"])
            self.assertEqual(got["workId"], c["workId"], c["caseId"])
        for c in data["urlIdentityCases"]:
            got = __import__("link_downloader.smartlib.identity", fromlist=["identity_from_url"]).identity_from_url(c["url"])
            self.assertEqual(got["resourceId"], c["resourceId"], c["caseId"])
            self.assertEqual(got["sourceUrl"], c["sourceUrl"], c["caseId"])
        for c in data["templateCases"]:
            r = plan_relative(template=c["template"], fields=c["fields"], ext=c["ext"], category=c["category"])
            self.assertEqual(r["ok"], c["expected"]["ok"], c["caseId"])
            self.assertEqual(r["relPath"], c["expected"]["relPath"], c["caseId"])
            self.assertEqual(r["filename"], c["expected"]["filename"], c["caseId"])
            self.assertEqual(r["ext"], c["expected"]["ext"], c["caseId"])
        from link_downloader.smartlib.templates import validate_template
        for bad in data["invalidTemplates"]:
            with self.assertRaises(ValueError, msg=f"must reject {bad}"):
                validate_template(bad)

    def test_jvm_matches_shared_fixture_and_index(self):
        out = run_jvm_checks()
        self.assertIn("PASS smart-library-v1", out)
        self.assertIn("assertions", out)

    def test_benchmark_100_and_1000(self):
        res = run_benchmark_scales(scales=(100, 1000))
        self.assertLess(res["1000"]["firstPage60Ms"]["median"], 50)
        self.assertLess(res["1000"]["keywordSearchMs"]["median"], 80)

    @unittest.skipUnless(os.environ.get("SL_PERF_FULL") == "1", "full 10k/50k benchmark via env SL_PERF_FULL=1")
    def test_full_perf_scales(self):
        res = run_benchmark_scales(scales=(100, 1000, 10000, 50000))
        out_dir = ROOT / "build" / "smart-library"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "performance-results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    unittest.main()
