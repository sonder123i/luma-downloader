"""General-purpose HTTP/HTTPS download engine and task management infrastructure.

Existing video, pan, gallery and comic pipelines are intentionally untouched:
this package provides its own isolated task records, staging directories and
single-owner download manager.
"""
