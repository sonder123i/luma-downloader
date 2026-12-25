"""Create a disposable debug-only source copy. Never patch the app tree."""
import shutil
import uuid
from pathlib import Path

here = Path(__file__).resolve().parent
android = here.parents[1]
tmp = android.parent / ".tmp"
dest = tmp / ("audit35-" + uuid.uuid4().hex[:12])
dest.mkdir(parents=True)
for sub in ("src", "compose", "res", "gradle"):
    shutil.copytree(android / sub, dest / sub)
for name in ("AndroidManifest.xml", "build.gradle.kts", "settings.gradle.kts", "gradle.properties", "lint-baseline.xml"):
    shutil.copy2(android / name, dest / name)


def patch(name, before, after):
    path = dest / name
    source = path.read_text(encoding="utf8")
    if source.count(before) != 1:
        raise ValueError(f"ambiguous injection point in {name}")
    path.write_text(source.replace(before, after), encoding="utf8")


patch("build.gradle.kts", 'providers.gradleProperty("linkAppId").orElse("app.link.mobile")',
      'providers.provider { "app.link.mobile.audit35" }')
patch("build.gradle.kts", 'file("../.tmp/a01/debug.keystore")',
      'file("../a01/debug.keystore")')
patch("AndroidManifest.xml", '<uses-permission android:name="android.permission.INTERNET"/>', '')
patch("AndroidManifest.xml", '<application ', '<application android:testOnly="true" ')
patch("AndroidManifest.xml", '</application>',
      '<activity android:name="app.link.mobile.AuditActivity" android:exported="true"/></application>')
shutil.copy2(here / "AuditActivity.kt", dest / "compose/app/link/mobile/AuditActivity.kt")
src = Path("src/app/link/mobile")
fetch = "void fetch(String id,String name,String raw,String ref,String label,File file,ActiveHandle handle)throws IOException {"
patch(src / "TransferService.java", fetch, fetch + """
        if (AuditActivity.synthetic()) {
            AuditActivity.fetch(file,raw,ref);
            return;
        }""")
request = "static JSONObject request(String path,String ref)throws Exception {"
patch(src / "PublicMedia.java", request, request + """
        if (AuditActivity.synthetic()) return AuditActivity.response(path);""")
for point, target in (("before", "store.publish(this);"), ("after", "require(store.index(uri,row.name));")):
    patch(src / "Publication.java", target, f'AuditActivity.stopAt("{point}",uri);\n            '+target)
patch(src / "MediaPublication.java", "String previous=prefs.getString",
      'if (AuditActivity.rejectCommit(prefs,id,uri))return false;\n        String previous=prefs.getString')
patch("compose/app/link/mobile/LinkViewModel.kt",
      'app.contentResolver.openFileDescriptor(uri, "r")?.use { true }',
      'AuditActivity.open(app,uri)?.use { true }')
print(dest.relative_to(android.parent).as_posix())
