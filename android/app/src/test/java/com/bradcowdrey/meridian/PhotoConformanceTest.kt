package com.bradcowdrey.meridian

import android.content.ContextWrapper
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import java.io.File

/**
 * SkylineManifest.resolve (the real resolver, fed through DataFiles.testSource and SkylineManifest.testResId) against
 * the photo contract in scripts/photo-index.py's docstring, which iOS and the Mac follow too.
 *
 * [contractCases]: a few hand-checked cases on the bundled data (Resources/Data).
 * [goldenCases]: every case of a golden file made by a reference resolver (cases.json: {"skylines", "index_published",
 * "index_unpublished", "cases": [{id, name, zone, cc, lat, lon, expected_published, expected_unpublished}]}), named by
 * the MERIDIAN_CONFORMANCE_CASES environment variable; skipped without it. Writes the cases whose key differs to
 * android-mismatches.json beside it, and fails if there are any.
 */
class PhotoConformanceTest {
    private val data = listOf(File("../../Resources/Data"), File("../Resources/Data"), File("Resources/Data"))
        .firstOrNull { File(it, "plates-remote.json").exists() }
    private val context = object : ContextWrapper(null) {}

    private fun optD(o: JSONObject, k: String): Double? = if (o.isNull(k)) null else o.optDouble(k, Double.NaN).takeIf { it.isFinite() }
    private fun optS(o: JSONObject, k: String): String? = if (o.isNull(k)) null else o.optString(k)

    /** Forgets the index read so far, so the next resolve reads [DataFiles.testSource]'s. */
    private fun resetRemotePlates() {
        val f = RemotePlates::class.java.getDeclaredField("loaded")
        f.isAccessible = true
        f.set(null, null)
    }

    /** Serves these two files as the data files; every built-in key in [skylines] counts as having a drawable. */
    private fun use(skylines: String, index: String) {
        val keys = HashSet<String>()
        JSONObject(skylines).getJSONArray("cities").let { a -> for (i in 0 until a.length()) keys.add(a.getJSONObject(i).getString("key")) }
        SkylineManifest.testResId = { key, night -> if (key in keys) (if (night) 2 else 1) else 0 }
        DataFiles.testSource = { name ->
            when (name) {
                "skylines.json" -> skylines
                "plates-remote.json" -> index
                else -> null
            }
        }
        resetRemotePlates()
    }

    @Before fun clear() = resetRemotePlates()

    @After fun restore() {
        DataFiles.testSource = null
        SkylineManifest.testResId = null
        resetRemotePlates()
    }

    private fun key(name: String, zone: String, cc: String?, lat: Double?, lon: Double?): String? =
        SkylineManifest.resolve(context, name, zone, cc, lat, lon).let { it.hosted?.key ?: it.photo?.key }

    @Test
    fun contractCases() {
        val dir = data
        assumeTrue("no Resources/Data", dir != null)
        use(File(dir, "skylines.json").readText(), File(dir, "plates-remote.json").readText())
        // 1: accents and case ignored; the key alone is no name; an unknown or different zone doesn't fit.
        assertEquals("hanoi", key("Ha Noi", "Asia/Ho_Chi_Minh", "VN", null, null))
        assertEquals("munich", key("MÜNCHEN", "Europe/Berlin", "DE", null, null))
        assertEquals("mumbai", key("Mumbai", "Asia/Calcutta", "IN", null, null))
        assertEquals("sceneriver", key("London", "Not/AZone", null, null, null))
        // 2: towns within 25 km; without coordinates the one town of that name in the country (the card's, else the zone's).
        assertEquals("denver", key("Littleton", "America/Denver", "US", 39.61, -105.02))
        assertEquals("denver", key("Littleton", "America/Denver", "US", null, null))
        assertEquals("denver", key("Littleton", "America/Denver", null, null, null))
        assertEquals("berlin", key("Weissensee", "Europe/Berlin", "DE", 52.55, 13.47))
        assertEquals("denver", key("Aurora", "America/Denver", "US", 39.73, -104.83))
        // 2, "default": a database town of no 1M+ metro inside a metro's radius shows its default scene, not that
        // metro (Boulder is not Denver), with or without coordinates.
        assertEquals("scenemountains", key("Boulder", "America/Denver", "US", 40.01, -105.27))
        assertEquals("scenemountains", key("Boulder", "America/Denver", "US", null, null))
        assertEquals("scenemountains", key("Layton", "America/Denver", "US", 41.06, -111.97))
        assertEquals("sceneriver", key("Racine", "America/Chicago", "US", 42.73, -87.78))
        assertEquals("sceneriver", key("Racine", "America/Chicago", "US", null, null))
        assertEquals("sceneriver", key("Hamilton", "America/Toronto", "CA", 43.25, -79.85))
        assertEquals("sceneriver", key("Hamilton", "America/Toronto", "CA", null, null))
        assertEquals("sceneriver", key("Toyota", "Asia/Tokyo", "JP", 35.08, 137.15))
        assertEquals("scenecoast", key("Jundiaí", "America/Sao_Paulo", "BR", -23.19, -46.88))
        assertEquals("sceneriver", key("Jundiaí", "America/Sao_Paulo", "BR", null, null))
        // 2, a shared name: without coordinates, a name the database has more than once in the country with different
        // photos is no town's (the one listed Madison is New York's, in New Jersey; Wisconsin's is in no metro).
        assertEquals("sceneriver", key("Madison", "America/Chicago", "US", null, null))
        assertEquals("sceneriver", key("Salem", "America/Los_Angeles", "US", null, null))
        assertEquals("sceneriver", key("Portland", "America/New_York", "US", null, null))
        assertEquals("sceneriver", key("Des Moines", "America/Chicago", "US", null, null))
        assertEquals("sceneriver", key("Madison", "America/New_York", "US", null, null))
        assertEquals("newyork", key("Madison", "America/New_York", "US", 40.76, -74.42))
        assertEquals("seattle", key("Des Moines", "America/Los_Angeles", "US", 47.4, -122.32))
        assertEquals("sceneriver", key("Madison", "America/Chicago", "US", 43.07, -89.4))
        // 2, a town of a metro whose photo isn't published yet: its default scene, never the built-in metro next door
        // (Akashi is Kobe's, not Osaka's; Crofton is Baltimore's, not Washington's). Once published: its own metro.
        assertEquals("sceneriver", key("Akashi", "Asia/Tokyo", "JP", 34.66, 135.01))
        assertEquals("sceneriver", key("Crofton", "America/New_York", "US", 39.0, -76.69))
        val published = JSONObject(File(dir, "plates-remote.json").readText())
        for (k in listOf("kobe-jp", "baltimore-us")) published.getJSONArray("plates").put(JSONObject().put("key", k).put("name", k))
        use(File(dir, "skylines.json").readText(), published.toString())
        assertEquals("kobe-jp", key("Akashi", "Asia/Tokyo", "JP", 34.66, 135.01))
        assertEquals("kobe-jp", key("Akashi", "Asia/Tokyo", "JP", null, null))
        assertEquals("baltimore-us", key("Crofton", "America/New_York", "US", 39.0, -76.69))
        assertEquals("baltimore-us", key("Crofton", "America/New_York", "US", null, null))
        assertEquals("sceneriver", key("Madison", "America/Chicago", "US", null, null))
        use(File(dir, "skylines.json").readText(), File(dir, "plates-remote.json").readText())
        // 3: metros, in the zone's country when the card has none. Only a database town opts out through "default":
        // a place the database doesn't know, beside Boulder and inside Denver's radius, shows Denver.
        assertEquals("denver", key("Meridian Test Hamlet", "America/Denver", null, 39.58, -105.11))
        assertEquals("denver", key("Meridian Test Boulder Hamlet", "America/Denver", "US", 40.03, -105.25))
        // 5: scenes; a lone latitude (or one out of range) is no coordinates.
        assertEquals("scenecoast", key("Beach Village", "Asia/Manila", "PH", 10.0, 123.0))
        assertEquals("sceneriver", key("Beach Village", "Asia/Manila", "PH", 10.0, null))
        assertEquals("sceneriver", key("Beach Village", "Asia/Manila", "PH", 10.0, 200.0))
    }

    @Test
    fun goldenCases() {
        val path = System.getenv("MERIDIAN_CONFORMANCE_CASES")
        assumeTrue("MERIDIAN_CONFORMANCE_CASES not set", path != null && File(path).exists())
        val casesFile = File(path!!)
        val doc = JSONObject(casesFile.readText())
        val skylines = File(doc.getString("skylines")).readText()
        val cases = doc.getJSONArray("cases")
        val out = JSONObject().put("cases", cases.length())
        var total = 0
        for (which in listOf("published", "unpublished")) {
            use(skylines, File(doc.getString("index_$which")).readText())
            val mismatches = JSONArray()
            for (i in 0 until cases.length()) {
                val c = cases.getJSONObject(i)
                val got = key(c.getString("name"), c.getString("zone"), optS(c, "cc"), optD(c, "lat"), optD(c, "lon"))
                val want = optS(c, "expected_$which")
                if (got != want) {
                    mismatches.put(JSONObject().put("id", c.getInt("id")).put("name", c.getString("name")).put("zone", c.getString("zone"))
                        .put("cc", c.opt("cc")).put("lat", c.opt("lat")).put("lon", c.opt("lon")).put("src", c.optString("src"))
                        .put("note", c.opt("note")).put("expected", want ?: JSONObject.NULL).put("step", c.opt("step_$which"))
                        .put("android", got ?: JSONObject.NULL))
                }
            }
            out.put(which, JSONObject().put("mismatches", mismatches.length()).put("list", mismatches))
            println("$which: ${cases.length()} cases, ${mismatches.length()} mismatches")
            total += mismatches.length()
        }
        File(casesFile.parentFile, "android-mismatches.json").writeText(out.toString(1))
        assertEquals("cases whose key differs from the reference (android-mismatches.json)", 0, total)
    }
}
