"""Common publication rules for native and external file downloads."""
import hashlib
import os

from .. import queue_publish
from ..file_guard import file_identity, locked_read
from .models import DownloadResult


def publish_download(request, engine, staged, folder, identity, sha):
    def conflict():
        return DownloadResult(task_id=request.task_id, status="failed", engine_used=engine,
                              error_code="conflict", error_action="change_location",
                              error_message="无法确认成品或同名文件，请检查保存目录后重试。")

    skip = request.conflict_policy == "skip"
    try:
        size = staged.lstat().st_size
        if not identity or file_identity(staged.lstat()) != identity:
            return conflict()
        target = queue_publish.publish_staged(staged, folder, request.filename, allow_numbering=not skip)
        if target is not None:
            # POSIX publication keeps a second link until stage cleanup.
            if os.name == "nt" and file_identity(target.lstat()) != identity:
                return conflict()
            return DownloadResult(task_id=request.task_id, status="completed", path=str(target),
                                  size=size, transferred_bytes=size, sha256=sha, engine_used=engine,
                                  published_identity=identity,
                                  checksum_verified=True if request.expected_sha256 else None)
        if not skip or not staged.exists() or not queue_publish.valid_name(request.filename):
            return conflict()
        target = folder / request.filename
        if target.resolve(strict=True) != target or not target.is_file():
            return conflict()
        with locked_read(target) as stream:
            st = os.fstat(stream.fileno())
            existing = file_identity(st)
            if not existing:
                return conflict()
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if file_identity(target.lstat()) != existing:
                return conflict()
    except (OSError, RuntimeError, ValueError):
        return conflict()
    if request.expected_sha256 and digest != request.expected_sha256.lower():
        return DownloadResult(task_id=request.task_id, status="failed", size=st.st_size,
                              sha256=digest, checksum_verified=False, engine_used=engine,
                              error_code="checksum_mismatch", error_action="change_location",
                              error_message="同名文件已存在且 SHA-256 校验不一致，未覆盖也未标记完成。")
    return DownloadResult(task_id=request.task_id, status="completed", size=st.st_size,
                          sha256=digest, checksum_verified=True if request.expected_sha256 else None,
                          engine_used=engine, skipped=True)
