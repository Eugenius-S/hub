package com.icons8.hub.mobile.channel

import org.json.JSONArray
import org.json.JSONObject

/**
 * The hub's direct port at home as its hello names it (hub spec d3212826 §3.1): its private IPv4 addresses and the
 * ports of its two names (`files` absent — Files goes through the service). Only a paired phone gets it, inside its
 * pinned TLS; nothing of it is announced on the network.
 */
data class Direct(val addrs: List<String>, val web: Int, val files: Int?) {
    fun port(files: Boolean): Int? = if (files) this.files else web

    fun toJson(): JSONObject = JSONObject().put("addrs", JSONArray(addrs)).put("web", web).apply { files?.let { put("files", it) } }

    companion object {
        private val DOTTED = Regex("^(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})$")

        /** a private IPv4 address of a home or office network (RFC 1918), dotted, nothing else */
        fun private(a: String): Boolean {
            val m = DOTTED.matchEntire(a) ?: return false
            val n = m.groupValues.drop(1).map { it.toInt() }
            if (n.any { it > 255 }) return false
            return n[0] == 10 || (n[0] == 172 && n[1] in 16..31) || (n[0] == 192 && n[1] == 168)
        }

        private fun port(j: JSONObject, key: String): Int? =
            if (j.has(key) && !j.isNull(key)) j.optInt(key, 0).takeIf { it in 1..65535 } else null

        /** hello's `direct`, or null: no field, a wrong shape, no private address — nothing to try */
        fun parse(j: JSONObject?): Direct? {
            if (j == null) return null
            val list = j.optJSONArray("addrs") ?: return null
            val addrs = (0 until minOf(list.length(), 4)).mapNotNull { list.optString(it, null) }.filter(::private).distinct()
            val web = port(j, "web") ?: return null
            if (addrs.isEmpty()) return null
            return Direct(addrs, web, port(j, "files"))
        }
    }
}

/**
 * The way one destination of a hub (its page, its Files) takes now (spec §5.1). UNKNOWN: the next connection goes
 * through the service while a probe of the direct port runs beside it (TRYING); the probe reached the hub — DIRECT,
 * else RELAY. DIRECT: a direct connection that does not open sends that request through the service and the way is
 * RELAY. RELAY: back to UNKNOWN on a new network, out of the background, a new address in hello, the local network
 * allowed — or when the service itself cannot be reached (at home without the internet the direct port still works).
 * No timers: every change comes from an event. `gen` keeps a probe of an earlier network from deciding the new one.
 */
class PathState {
    enum class Way { UNKNOWN, TRYING, DIRECT, RELAY }
    enum class Plan { RELAY, DIRECT, RELAY_AND_PROBE }

    @Volatile var way = Way.UNKNOWN
        private set
    private var gen = 0

    /** the way for the next connection; `canDirect` — a direct port known, Wi-Fi or cable, allowed */
    @Synchronized
    fun plan(canDirect: Boolean): Pair<Plan, Int> {
        if (!canDirect) return Plan.RELAY to gen
        return when (way) {
            Way.DIRECT -> Plan.DIRECT to gen
            Way.UNKNOWN -> { way = Way.TRYING; Plan.RELAY_AND_PROBE to gen }
            Way.TRYING, Way.RELAY -> Plan.RELAY to gen
        }
    }

    /** a probe started at `g` ended; true when the way became DIRECT now */
    @Synchronized
    fun probed(g: Int, ok: Boolean): Boolean {
        if (g != gen || way != Way.TRYING) return false
        way = if (ok) Way.DIRECT else Way.RELAY
        return ok
    }

    /** a direct connection reached the hub outside a probe (the service failed, the remembered address worked) */
    @Synchronized
    fun reached(): Boolean {
        val was = way
        way = Way.DIRECT
        return was != Way.DIRECT
    }

    @Synchronized
    fun directFailed() {
        if (way == Way.DIRECT) way = Way.RELAY
    }

    /** the service could not be reached: a direct try may now be worth it; true when it is (the way was not DIRECT) */
    @Synchronized
    fun relayFailed(): Boolean {
        if (way == Way.DIRECT) return false
        gen++
        way = Way.UNKNOWN
        return true
    }

    /** a new network, back from the background, a new address, the local network just allowed */
    @Synchronized
    fun reset() {
        gen++
        way = Way.UNKNOWN
    }
}
