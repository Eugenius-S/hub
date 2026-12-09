package com.icons8.hub.mobile.hubview

import android.content.pm.ApplicationInfo
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.icons8.hub.mobile.MainActivity
import com.icons8.hub.mobile.channel.Channel
import com.icons8.hub.mobile.channel.DeviceKeys
import com.icons8.hub.mobile.channel.Direct
import com.icons8.hub.mobile.channel.Hello
import com.icons8.hub.mobile.channel.HubClient
import com.icons8.hub.mobile.channel.HubCookies
import com.icons8.hub.mobile.channel.HubPaths
import com.icons8.hub.mobile.channel.LocalNet
import com.icons8.hub.mobile.channel.PathState
import com.icons8.hub.mobile.channel.Seal
import com.icons8.hub.mobile.proxy.LoopbackProxy
import java.io.File
import java.net.InetSocketAddress

/**
 * The shell's handle on the hub's window: open(hub) and close(); back come only events — "closed" (the person went
 * back to the list, or the window was replaced), "failed" (the channel could not bring the page: its reason) and
 * "revoked" (the hub no longer knows this phone). The bridge lives only in the shell's own WebView: the hub's window
 * has none.
 *
 * A paired hub comes as {id: route, name, channel: {s, k}, ports: {web, files}}: the window loads the loopback proxy,
 * the proxy carries the page over the pinned channel. A debug build also takes channel.dial ("127.0.0.1:<port>", a
 * stand behind `adb reverse`) and a plain loopback hub {id, name, web, files} without a channel.
 */
@CapacitorPlugin(name = "HubView")
class HubViewPlugin : Plugin() {
    private var window: HubWindow? = null
    private var proxy: LoopbackProxy? = null

    private fun debuggable() = (context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0

    @PluginMethod
    fun open(call: PluginCall) {
        val id = call.getString("id")
        val name = call.getString("name") ?: ""
        if (id.isNullOrEmpty()) return call.reject("bad hub", "bad_hub")
        val ch = call.getObject("channel")
        if (ch != null) return openChannel(call, id, name, ch)
        // a hub by its own address: its page in the window as a browser would load it, no hello, no key, no proxy
        call.getString("address")?.let { return openAddress(call, id, name, it) }
        val web = call.getString("web")
        val files = call.getString("files")
        // without a channel: only a debug build, only this phone's loopback
        if (!debuggable() || origin(web)?.startsWith("http://127.0.0.1:") != true ||
            (files != null && origin(files)?.startsWith("http://127.0.0.1:") != true)) {
            return call.reject("bad hub", "bad_hub")
        }
        show(call, HubWindow.Hub(id, name, web!!, files, to = call.getString("to")), null)
    }

    /** http(s) and a host, nothing else of a link's (no user, no path): the origin the window loads. */
    private fun openAddress(call: PluginCall, id: String, name: String, address: String) {
        val u = LinkPolicy.parse(address)
        val scheme = u?.scheme?.lowercase()
        if (u == null || (scheme != "http" && scheme != "https") || u.host.isNullOrEmpty() || u.rawUserInfo != null ||
            !(u.rawPath.isNullOrEmpty() || u.rawPath == "/") || u.rawQuery != null || u.rawFragment != null) {
            return call.reject("bad hub", "bad_hub")
        }
        val web = scheme + "://" + u.rawAuthority
        show(call, HubWindow.Hub(id, name, web, null, direct = true), null)
    }

    /** Each hub's window has its own WebView profile (cookies, storage, cache) only where the system WebView has
     * profiles (MULTI_PROFILE, WebView 110+). Without them every hub shares one store: with a single hub there is no
     * other hub's data in it, so it opens; with two or more none opens until the WebView is updated (the audit, 08.12).
     * A debug build takes <files>/e2e-no-multi-profile for a WebView without profiles. */
    private fun profilesIsolated() = androidx.webkit.WebViewFeature.isFeatureSupported(androidx.webkit.WebViewFeature.MULTI_PROFILE) &&
        !(debuggable() && File(context.filesDir, "e2e-no-multi-profile").exists())

    private fun pairedHubs() = File(context.filesDir, "hubs").listFiles()
        ?.count { File(com.icons8.hub.mobile.channel.Slots.dir(it), "device").isFile } ?: 0

    private fun openChannel(call: PluginCall, route: String, name: String, ch: JSObject) {
        if (!profilesIsolated() && pairedHubs() > 1) {
            return call.reject("the system WebView has no profiles: one store for every hub", "webview_old")
        }
        val dial = ch.getString("dial")?.takeIf { debuggable() }?.let {
            val host = it.substringBeforeLast(':')
            val port = it.substringAfterLast(':').toIntOrNull() ?: return call.reject("bad dial", "bad_hub")
            if (host != "127.0.0.1") return call.reject("bad dial", "bad_hub")
            InetSocketAddress(host, port)
        }
        val channel = try {
            Channel(route, ch.getString("s") ?: "", ch.getString("k") ?: "", dial)
        } catch (e: IllegalArgumentException) {
            return call.reject("bad channel: ${e.message}", "bad_hub")
        }
        val dir = File(context.filesDir, "hubs/$route").apply { mkdirs() }
        val cookies = HubCookies(File(dir, "cookies.bin"), Seal::seal, Seal::open)
        val keys = DeviceKeys(com.icons8.hub.mobile.channel.Slots.alias(context, route))
        val client = HubClient.build(channel, keys, cookies)
        // the hub's two ways (hub spec d3212826 §5): the direct port at home its last hello named, until hello says again
        val net = localNet()
        val hubPaths = HubPaths(channel, client, keys, cookies, network = { net.factory() }) { files, way -> pathChanged(route, files, way) }
        paths = hubPaths
        hubPaths.learned(savedDirect(route))
        val ports = call.getObject("ports")
        val events = object : LoopbackProxy.Events {
            // the page's own document could not come: a changed key is the list's to say (the window closes); the rest
            // — no network, no hub, a broken channel — the window's loading screen says, with "Try again"
            override fun failed(reason: String) {
                if (reason == "key_changed") notifyListeners("failed", JSObject().put("id", route).put("reason", reason))
                else activity.runOnUiThread { if (window?.hub?.id == route) window?.loading?.failed(reason) }
            }
            override fun revoked() = notifyListeners("revoked", JSObject().put("id", route))
            override fun answered() {
                val n = brought.incrementAndGet()
                activity.runOnUiThread { if (window?.hub?.id == route) window?.loading?.progress(n) }
            }
        }
        // the proxy and the window at once — the person sees the hub's name and "Connecting…" — then the hub's hello:
        // a hub too old, a phone unpaired, a changed key go back to the list; no network or no hub — the window says
        // so with "Try again"; an app below mobile_min opens the hub and is told to update
        if (debuggable()) {   // the e2e's short silence for a dead stream (seconds)
            LoopbackProxy.streamSilence = File(context.filesDir, "e2e-stream-silence").takeIf { it.isFile }
                ?.readText()?.trim()?.toLongOrNull() ?: 45L
        }
        val p = LoopbackProxy(client, channel.webBase, channel.filesBase, events,
            ports?.optInt("web", 0) ?: 0, ports?.optInt("files", 0) ?: 0, hubPaths)
        p.start()
        val hub = HubWindow.Hub(route, name, p.rules.localWeb, p.rules.localFiles, p.secret, call.getString("to"))
        show(call, hub, p) { hello(call, hubPaths, channel.webBase, hub, p) }
    }

    // ---- the direct way at home (hub spec d3212826 §5): the network, the permission, the label, the stream moved

    private var paths: HubPaths? = null
    private var net: LocalNet? = null

    private fun localNet(): LocalNet = net ?: LocalNet(context) {
        paths?.reset()          // a new network: both destinations start over; the page's stream follows the new way
        reroute()
    }.also { net = it; it.start() }

    /** back from the background: the network may be another one (the phone left home or came back) */
    override fun handleOnResume() {
        super.handleOnResume()
        if (paths != null) {
            paths?.reset()
            reroute()
        }
    }

    private fun directPrefs() = context.getSharedPreferences("hub-direct", android.content.Context.MODE_PRIVATE)

    /** the direct port the hub's last hello named — at home without the internet hello cannot come, this can */
    private fun savedDirect(route: String): Direct? = try {
        directPrefs().getString(route, null)?.let { Direct.parse(org.json.JSONObject(it)) }
    } catch (e: org.json.JSONException) {
        null
    }

    private fun keepDirect(route: String, d: Direct?) {
        directPrefs().edit().apply { if (d == null) remove(route) else putString(route, d.toJson().toString()) }.apply()
    }

    /** a destination's way changed: the shell's list says how the hub is reached; direct now — the stream moves too */
    private fun pathChanged(route: String, files: Boolean, way: PathState.Way) {
        val p = paths ?: return
        // a direct port known, Wi-Fi there, the local network not allowed: through the service, and the list says why
        val denied = p.direct != null && net?.present() == true && net?.allowed() == false
        notifyListeners("path", JSObject().put("id", route).put("web", if (denied) "relay" else p.web.way.name.lowercase())
            .put("files", p.files.way.name.lowercase()).put("allowed", !denied))
        if (way == PathState.Way.DIRECT && !files) reroute()
    }

    /** the page's stream to the way the proxy takes now, with no break (the page's window.__hubReroute) */
    private fun reroute() {
        activity?.runOnUiThread { window?.web?.evaluateJavascript("window.__hubReroute && window.__hubReroute()", null) }
    }

    /**
     * Android 17+: the local network needs the person's yes. Asked once, the first time the hub named a direct port
     * while the phone is on Wi-Fi — the app's own words first (what it gives), then the system's question; meanwhile
     * the hub comes through the service. Yes — the ways start over (direct now); no — the service, not asked again
     * (the system's settings can still allow it).
     */
    private fun askLocalNetwork(d: Direct?) {
        val n = net ?: return
        if (d == null || n.allowed() || !n.present() || directPrefs().getBoolean(ASKED, false)) return
        directPrefs().edit().putBoolean(ASKED, true).apply()
        val a = activity as? MainActivity ?: return
        a.runOnUiThread {
            android.app.AlertDialog.Builder(a)
                .setTitle(com.icons8.hub.mobile.R.string.direct_ask_title)
                .setMessage(com.icons8.hub.mobile.R.string.direct_ask_text)
                .setPositiveButton(com.icons8.hub.mobile.R.string.direct_ask_yes) { _, _ ->
                    a.askPermission(LocalNet.PERMISSION) { ok -> if (ok) { paths?.reset(); reroute() } }
                }
                .setNegativeButton(com.icons8.hub.mobile.R.string.direct_ask_no, null)
                .show()
        }
    }

    /** Asks the hub's hello (again after "Try again"), then loads its page — or says why not. */
    private fun hello(call: PluginCall, hubPaths: HubPaths, webBase: String, hub: HubWindow.Hub, p: LoopbackProxy) {
        retry = null
        kotlin.concurrent.thread(name = "hub-hello") {
            val hello = try {
                Hello.ask({ hubPaths.execute(false, it) }, webBase, appVersion())
            } catch (e: Exception) {
                val reason = LoopbackProxy.reason(e)
                if (reason == "key_changed") {   // (the call answered first: the list's closing would answer "closed")
                    pendingDone(call) { it.reject(reason, reason) }
                    return@thread notifyListeners("failed", JSObject().put("id", hub.id).put("reason", reason))
                }
                return@thread activity.runOnUiThread {
                    if (window?.hub?.id != hub.id) return@runOnUiThread
                    window?.loading?.failed(reason)
                    retry = { window?.loading?.connecting(); hello(call, hubPaths, webBase, hub, p) }
                }
            }
            when (hello) {
                Hello.Answer.HubTooOld -> return@thread activity.runOnUiThread {
                    pendingDone(call) { it.reject("hub_old", "hub_old") }   // the list says it
                    if (window?.hub?.id == hub.id) quietly { window?.close("hub_old") }
                }
                Hello.Answer.Revoked -> {
                    pendingDone(call) { it.reject("revoked", "revoked") }
                    return@thread notifyListeners("revoked", JSObject().put("id", hub.id))
                }
                is Hello.Answer.Ok -> {
                    hubPaths.learned(hello.direct)
                    keepDirect(hub.id, hello.direct)
                    askLocalNetwork(hello.direct)
                }
            }
            activity.runOnUiThread {
                val w = window?.takeIf { it.hub.id == hub.id } ?: return@runOnUiThread
                startPage(w)
                retry = { startPage(w) }
                if ((hello as Hello.Answer.Ok).updateApp) {
                    android.widget.Toast.makeText(activity, com.icons8.hub.mobile.R.string.update_app, android.widget.Toast.LENGTH_LONG).show()
                }
                pendingDone(call) {
                    it.resolve(JSObject().put("id", hub.id).put("web", hub.web).put("updateApp", hello.updateApp)
                        .put("ports", JSObject().put("web", p.webPort).put("files", p.filesPort)))
                }
            }
        }
    }

    private fun startPage(w: HubWindow) {
        brought.set(0)
        w.start(pages().getInt(w.hub.id, 0))
    }

    // ---- the open call: answered once — when the page starts, or with why not (the window closed first: "closed")

    private var pending: PluginCall? = null
    private var retry: (() -> Unit)? = null
    private val brought = java.util.concurrent.atomic.AtomicInteger()
    private var quiet = false

    private fun pendingDone(call: PluginCall, answer: (PluginCall) -> Unit) {
        synchronized(this) {
            if (pending !== call) return
            pending = null
        }
        answer(call)
    }

    private fun quietly(close: () -> Unit) {
        quiet = true
        try { close() } finally { quiet = false }
    }

    /** How many files each hub's page took last time (the loading bar's whole). */
    private fun pages() = context.getSharedPreferences("hub-pages", android.content.Context.MODE_PRIVATE)

    private fun appVersion(): String = try {
        context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "0"
    } catch (e: Exception) {
        "0"
    }

    /**
     * The window on the screen with its loading screen; then — a channel's hub: its hello (`then`), the call answered
     * when the page starts; a plain loopback hub (a debug build): its page at once.
     */
    private fun show(call: PluginCall, hub: HubWindow.Hub, p: LoopbackProxy?, then: (() -> Unit)? = null) {
        val activity = activity as MainActivity
        activity.runOnUiThread {
            window?.close("replaced")
            proxy = p
            com.icons8.hub.mobile.push.Pushes(activity).clearHub(hub.id)   // its banners are no news once it is open
            val w = HubWindow(activity, activity.windowHost(::closed, { retry?.invoke() }, ::ready), hub.copy(hubs = hubsOf(call)))
            window = w
            w.show()
            if (then == null) {
                startPage(w)
                retry = { startPage(w) }
                return@runOnUiThread call.resolve(JSObject().put("id", hub.id).put("web", hub.web).put("updateApp", false))
            }
            synchronized(this) { pending = call }
            then()
        }
    }

    /** The shell's hubs (id, name) for the window's list: bad entries are left out, at most 50. */
    private fun hubsOf(call: PluginCall): List<Pair<String, String>> {
        val a = call.getArray("hubs") ?: return emptyList()
        return (0 until minOf(a.length(), 50)).mapNotNull { i ->
            val o = a.optJSONObject(i) ?: return@mapNotNull null
            val id = o.optString("id")
            if (id.isEmpty()) null else id to o.optString("name").take(80)
        }
    }

    private fun ready(id: String) {
        if (window?.hub?.id == id) pages().edit().putInt(id, brought.get()).apply()
    }

    @PluginMethod
    fun close(call: PluginCall) {
        activity.runOnUiThread {
            window?.close("shell")
            call.resolve()
        }
    }

    private fun closed(id: String, why: String) {
        if (window?.hub?.id == id) {
            window = null
            retry = null
            proxy?.stop()   // a new launch secret on the next open
            proxy = null
            paths = null
            pending?.let { c -> pendingDone(c) { it.reject("closed", "closed") } }   // closed before its page came
        }
        if (!quiet) notifyListeners("closed", JSObject().put("id", id).put("why", why))
    }

    companion object {
        private const val ASKED = "local-net-asked"   // the app asked for the local network once: not again
    }
}
