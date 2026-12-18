package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import java.io.File

/** The shared vector files of the walk logic (tests/vectors, read in place from the repository like trackpolicy.json). */
object WalkVectors {
    fun load(name: String): JSONObject {
        val root = System.getProperty("biruni.repo") ?: error("biruni.repo not set")
        return JSONObject(File(root, "tests/vectors/$name").readText(Charsets.UTF_8))
    }

    fun isNull(v: Any?) = v == null || v == JSONObject.NULL

    fun doubles(a: JSONArray?): DoubleArray? =
        if (a == null) null else DoubleArray(a.length()) { if (a.isNull(it)) Double.NaN else a.getDouble(it) }

    fun optDoubles(o: JSONObject, key: String): DoubleArray? = if (o.isNull(key)) null else doubles(o.getJSONArray(key))

    fun ints(a: JSONArray): IntArray = IntArray(a.length()) { a.getInt(it) }

    fun near(path: String, exp: Double, got: Double, tol: Double) {
        assertTrue("$path: expected $exp, got $got", Math.abs(exp - got) <= tol)
    }

    /** Both arrays hold the same numbers within tol (a null on one side only is a difference). */
    fun nearAll(path: String, exp: DoubleArray?, got: DoubleArray?, tol: Double) {
        if (exp == null || got == null) { assertTrue("$path: expected ${exp?.toList()}, got ${got?.toList()}", exp == null && got == null); return }
        assertEquals("$path length", exp.size, got.size)
        for (i in exp.indices) near("$path[$i]", exp[i], got[i], tol)
    }

    /**
     * Compares two JSON values: the same keys and the same length, numbers within tol (a key can name its own tolerance),
     * everything else exactly. The path says where a difference is.
     */
    fun same(exp: Any?, got: Any?, path: String, tol: (String) -> Double = { 1e-6 }) {
        val eNull = isNull(exp)
        val gNull = isNull(got)
        if (eNull || gNull) { assertTrue("$path: expected $exp, got $got", eNull && gNull); return }
        when (exp) {
            is JSONObject -> {
                assertTrue("$path: not an object ($got)", got is JSONObject)
                val g = got as JSONObject
                assertEquals("$path keys", exp.keys().asSequence().toSet(), g.keys().asSequence().toSet())
                for (k in exp.keys()) same(exp.get(k), g.get(k), "$path.$k", tol)
            }
            is JSONArray -> {
                assertTrue("$path: not an array ($got)", got is JSONArray)
                val g = got as JSONArray
                assertEquals("$path length", exp.length(), g.length())
                for (i in 0 until exp.length()) same(exp.get(i), g.get(i), "$path[$i]", tol)
            }
            is Number -> {
                assertTrue("$path: not a number ($got)", got is Number)
                near(path, exp.toDouble(), (got as Number).toDouble(), tol(path))
            }
            else -> assertEquals(path, exp, got)
        }
    }
}
