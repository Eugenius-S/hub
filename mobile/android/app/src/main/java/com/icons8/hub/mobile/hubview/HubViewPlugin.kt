package com.icons8.hub.mobile.hubview

import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import com.icons8.hub.mobile.MainActivity

/**
 * The shell's handle on the hub's window: open(hub) and close(); back come only events — "closed" (the person went
 * back to the list, or the window was replaced) and "failed". The bridge lives only in the shell's own WebView: the
 * hub's window has none.
 */
@CapacitorPlugin(name = "HubView")
class HubViewPlugin : Plugin() {
    private var window: HubWindow? = null

    @PluginMethod
    fun open(call: PluginCall) {
        val id = call.getString("id")
        val name = call.getString("name") ?: ""
        val web = call.getString("web")
        val files = call.getString("files")
        // only the app's own loopback: the proxy of M2 (and a stand's port in a test build) — never a remote address
        if (id.isNullOrEmpty() || origin(web)?.startsWith("http://127.0.0.1:") != true ||
            (files != null && origin(files)?.startsWith("http://127.0.0.1:") != true)) {
            call.reject("bad hub", "bad_hub")
            return
        }
        val activity = activity as MainActivity
        activity.runOnUiThread {
            window?.close("replaced")
            val w = HubWindow(activity, activity.windowHost(::closed), HubWindow.Hub(id, name, web!!, files))
            window = w
            w.show()
            call.resolve(JSObject().put("id", id))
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
        if (window?.hub?.id == id) window = null
        notifyListeners("closed", JSObject().put("id", id).put("why", why))
    }
}
