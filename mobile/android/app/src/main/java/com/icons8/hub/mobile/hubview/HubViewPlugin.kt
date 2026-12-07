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
import com.icons8.hub.mobile.channel.Hello
import com.icons8.hub.mobile.channel.HubClient
import com.icons8.hub.mobile.channel.HubCookies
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
        val web = call.getString("web")
        val files = call.getString("files")
        // without a channel: only a debug build, only this phone's loopback
        if (!debuggable() || origin(web)?.startsWith("http://127.0.0.1:") != true ||
            (files != null && origin(files)?.startsWith("http://127.0.0.1:") != true)) {
            return call.reject("bad hub", "bad_hub")
        }
        show(call, HubWindow.Hub(id, name, web!!, files, to = call.getString("to")), null)
    }

    private fun openChannel(call: PluginCall, route: String, name: String, ch: JSObject) {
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
        val client = HubClient.build(channel, DeviceKeys("device-$route"), cookies)
        val ports = call.getObject("ports")
        val events = object : LoopbackProxy.Events {
            override fun failed(reason: String) = notifyListeners("failed", JSObject().put("id", route).put("reason", reason))
            override fun revoked() = notifyListeners("revoked", JSObject().put("id", route))
        }
        // the hub's hello first, off the main thread: a hub too old, a phone unpaired, a channel down — said before any
        // window shows; an app below mobile_min opens the window and is told to update
        kotlin.concurrent.thread(name = "hub-hello") {
            val hello = try {
                Hello.ask(client, channel.webBase, appVersion())
            } catch (e: Exception) {
                val reason = LoopbackProxy.reason(e)
                events.failed(reason)
                return@thread call.reject(reason, reason)
            }
            when (hello) {
                Hello.Answer.HubTooOld -> return@thread call.reject("hub_old", "hub_old")
                Hello.Answer.Revoked -> { events.revoked(); return@thread call.reject("revoked", "revoked") }
                is Hello.Answer.Ok -> {}
            }
            val p = LoopbackProxy(client, channel.webBase, channel.filesBase, events,
                ports?.optInt("web", 0) ?: 0, ports?.optInt("files", 0) ?: 0)
            p.start()
            show(call, HubWindow.Hub(route, name, p.rules.localWeb, p.rules.localFiles, p.secret, call.getString("to")), p,
                (hello as Hello.Answer.Ok).updateApp)
        }
    }

    private fun appVersion(): String = try {
        context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "0"
    } catch (e: Exception) {
        "0"
    }

    private fun show(call: PluginCall, hub: HubWindow.Hub, p: LoopbackProxy?, updateApp: Boolean = false) {
        val activity = activity as MainActivity
        activity.runOnUiThread {
            window?.close("replaced")
            proxy = p
            com.icons8.hub.mobile.push.Pushes(activity).clearHub(hub.id)   // its banners are no news once it is open
            val w = HubWindow(activity, activity.windowHost(::closed), hub)
            window = w
            w.show()
            if (updateApp) {
                android.widget.Toast.makeText(activity, com.icons8.hub.mobile.R.string.update_app, android.widget.Toast.LENGTH_LONG).show()
            }
            val ret = JSObject().put("id", hub.id).put("web", hub.web).put("updateApp", updateApp)
            if (p != null) ret.put("ports", JSObject().put("web", p.webPort).put("files", p.filesPort))
            call.resolve(ret)
        }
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
            proxy?.stop()   // a new launch secret on the next open
            proxy = null
        }
        notifyListeners("closed", JSObject().put("id", id).put("why", why))
    }
}
