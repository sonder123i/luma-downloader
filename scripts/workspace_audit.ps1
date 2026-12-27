$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    @"
import os, re, sys
from pathlib import Path
from urllib.parse import unquote
errors = []
for name in ('build', 'dist', '.tmp', 'archives', 'docs', 'tests'):
    root = Path(name)
    if not root.exists() or root.is_junction() or root.is_symlink():
        continue
    count = size = 0
    skipped = []
    for base, dirs, files in os.walk(root, onerror=skipped.append):
        dirs[:] = [d for d in dirs if not (Path(base)/d).is_junction() and not (Path(base)/d).is_symlink()]
        for f in files:
            try:
                size += (Path(base)/f).lstat().st_size
                count += 1
            except OSError as exc:
                skipped.append(exc)
    print(f'{name}: {count} files, {size/1048576:.2f} MiB, {len(skipped)} skipped')
for f in Path().iterdir():
    if f.suffix.lower() in ('.zip','.log','.pyc','.apk','.exe') or (f.suffix == '.md' and f.name not in ('AGENTS.md','BUILDING.md','CHANGELOG.md','CODE_OF_CONDUCT.md','CONTRIBUTING.md','LICENSES.md','README.md','README.en.md','ROADMAP.md','THIRD-PARTY-NOTICES.md')):
        errors.append(f'Review root entry: {f}')
docs = [*Path().glob('*.md'), *Path('docs').rglob('*.md')]
for f in docs:
    for link in re.findall(r'\]\(([^)\r\n]+)\)', f.read_text(encoding='utf-8-sig')):
        target = unquote(link.split('#')[0])
        if target and not target.startswith('/') and ':' not in target and '.tmp/' not in target.replace(chr(92), '/') and 'build/' not in target.replace(chr(92), '/') and not (f.parent/target).exists():
            errors.append(f'{f}: missing {target}')
print(f'{len(docs)} documents checked, {len(errors)} issues')
for err in errors:
    print(err)
sys.exit(bool(errors))
"@ | & .\.venv\Scripts\python.exe -B -
    if ($LASTEXITCODE) { throw 'Workspace audit failed' }
} finally { Pop-Location }
