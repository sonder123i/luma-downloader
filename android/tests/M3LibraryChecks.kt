package app.link.mobile

fun main() {
    val primary = "content://media/external_primary/downloads"
    val merged = "content://media/external/downloads"
    val known = mutableSetOf("$merged/31", "$merged/32")
    check(primaryAliasId("$primary/31", primary) == 31L)
    check(primaryAliasId("$merged/31", primary) == null)
    check(primaryAliasId("$primary/031", primary) == null)
    check(primaryAliasId("content://media/abcd-1234/downloads/31", primary) == null)
    fun scan(id: Long, volume: String? = "external_primary") =
        newPrimaryDownload(known, volume, id, primary, merged)
    check(scan(31) == null && scan(32) == null)
    check(scan(33, "abcd-1234") == null && scan(33, null) == null)
    check(scan(0) == null)
    known += "content://media/abcd-1234/downloads/33"
    known += "content://media/external/video/media/33"
    check(scan(33) == "$primary/33")
    known += "$primary/33"
    check(scan(33) == null && scan(331) == "$primary/331")
}
