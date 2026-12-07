package com.icons8.hub.mobile.hubview

import android.app.Activity
import android.view.View
import android.webkit.WebView
import androidx.core.content.ContextCompat
import androidx.core.util.Consumer
import androidx.webkit.ScriptHandler
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import androidx.window.java.layout.WindowInfoTrackerCallbackAdapter
import androidx.window.layout.FoldingFeature
import androidx.window.layout.WindowInfoTracker
import androidx.window.layout.WindowLayoutInfo
import java.util.Locale

/**
 * Where the screen of a foldable is bent, told to the hub's page. WindowManager's FoldingFeature (a half-open fold) is
 * turned into the page's own terms — `data-hub-fold="book|tabletop"` on <html>, and `--hub-fold-start`,
 * `--hub-fold-size` in the window's CSS pixels, counted from the WebView's own edge, not the screen's. The page
 * (modules/web/static/js/hinge.js, css/hinge.css) lays itself out by them. A flat or closed phone, or a fold the window
 * does not cover, has no attribute and no variables.
 *
 * The script only writes: no message handler, no JavaScript interface, nothing comes back to this side. It is written
 * twice over, so that no page load misses it: as a document-start script (re-registered at each change, the next page
 * has the fold before its first paint) and into the page that is open now.
 */
class Fold(
    private val activity: Activity,
    private val web: WebView,
    private val rules: Set<String>,
    private val hubOrigin: String,
) {
    /** The fold in the page's terms: [kind] "book" (a vertical fold) or "tabletop" (a horizontal one), CSS pixels. */
    data class State(val kind: String, val start: Double, val size: Double)

    private val tracker = WindowInfoTrackerCallbackAdapter(WindowInfoTracker.getOrCreate(activity))
    private val listener = Consumer<WindowLayoutInfo> { info -> layout = info; update() }
    private val relayout = View.OnLayoutChangeListener { _, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom ->
        if (left != oldLeft || top != oldTop || right != oldRight || bottom != oldBottom) update()   // the keyboard or the insets moved the page under the fold
    }
    private var layout: WindowLayoutInfo? = null
    private var written: State? = null
    private var wrote = false
    private var script: ScriptHandler? = null
    private var running = false
    private var tries = 0
    private val again = Runnable { writeLive() }

    fun start() {
        running = true
        tracker.addWindowLayoutInfoListener(activity, ContextCompat.getMainExecutor(activity), listener)
        web.addOnLayoutChangeListener(relayout)
    }

    fun stop() {
        running = false
        web.removeCallbacks(again)
        tracker.removeWindowLayoutInfoListener(listener)
        web.removeOnLayoutChangeListener(relayout)
        script?.remove()
        script = null
    }

    private fun current(): State? {
        val feature = layout?.displayFeatures?.filterIsInstance<FoldingFeature>()?.firstOrNull() ?: return null
        if (web.width <= 0 || web.height <= 0) return null
        val at = IntArray(2)
        web.getLocationInWindow(at)
        val b = feature.bounds
        return state(
            vertical = feature.orientation == FoldingFeature.Orientation.VERTICAL,
            halfOpened = feature.state == FoldingFeature.State.HALF_OPENED,
            left = b.left, top = b.top, right = b.right, bottom = b.bottom,
            viewX = at[0], viewY = at[1], viewWidth = web.width, viewHeight = web.height,
            density = web.resources.displayMetrics.density,
        )
    }

    private fun update() {
        if (!running) return
        val now = current()
        if (wrote && now == written) return
        wrote = true
        written = now
        if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
            script?.remove()
            script = WebViewCompat.addDocumentStartJavaScript(web, write(now, guardTop = true), rules)
        }
        tries = 0
        web.removeCallbacks(again)
        writeLive()
    }

    /**
     * Into the page that is open now (a fold that changes under a running page). The first page of a window is still on
     * its way when the system reports the fold: it is looked for again every quarter of a second (ten seconds at most), and
     * another origin gets nothing.
     */
    private fun writeLive() {
        if (!running) return
        if (origin(web.url) == hubOrigin) {
            web.evaluateJavascript(write(written, guardTop = false), null)
        } else if (++tries <= 40) {
            web.postDelayed(again, 250)
        }
    }

    companion object {
        /**
         * A fold in the window as the page sees it. The feature's [left, top, right, bottom] are in the window's pixels,
         * the WebView is at (viewX, viewY) with its size; the answer is in CSS pixels (px / density) from the WebView's
         * own edge. Null: not half open, no fold in the view, a view of no size. A hinge of no width is a fold of size 0.
         */
        fun state(
            vertical: Boolean, halfOpened: Boolean,
            left: Int, top: Int, right: Int, bottom: Int,
            viewX: Int, viewY: Int, viewWidth: Int, viewHeight: Int,
            density: Float,
        ): State? {
            if (!halfOpened || density <= 0f || viewWidth <= 0 || viewHeight <= 0) return null
            val from = (if (vertical) left - viewX else top - viewY)
            val to = (if (vertical) right - viewX else bottom - viewY)
            val extent = if (vertical) viewWidth else viewHeight
            // a hinge may have no width at all (a fold that hides nothing: Pixel Fold) — it is still a line; a negative one is nothing
            // the whole hinge must lie in the view (a window cut through it, or beside it, has no fold to lay out around: a
            // negative start would break the page's grid); a line of no width must lie strictly inside
            if (to < from || from < 0 || to > extent || (to == from && (from == 0 || from == extent))) return null
            return State(if (vertical) "book" else "tabletop", from / density.toDouble(), (to - from) / density.toDouble())
        }

        private fun css(v: Double): String {
            val s = String.format(Locale.ROOT, "%.2f", v).trimEnd('0').trimEnd('.')
            return if (s.isEmpty() || s == "-0") "0" else s
        }

        /**
         * The script that writes the fold (or takes it off when [s] is null). An IIFE: it names nothing global, reads
         * nothing back and answers nothing. At document start <html> may not exist yet — then it waits for it.
         * [guardTop] — as a document-start script it is run in every frame of the origin: only the top one gets it.
         */
        fun write(s: State?, guardTop: Boolean): String {
            val set = if (s == null) {
                "h.removeAttribute('data-hub-fold');h.style.removeProperty('--hub-fold-start');h.style.removeProperty('--hub-fold-size');"
            } else {
                "h.setAttribute('data-hub-fold','${s.kind}');h.style.setProperty('--hub-fold-start','${css(s.start)}px');" +
                    "h.style.setProperty('--hub-fold-size','${css(s.size)}px');"
            }
            return "(function(){" + (if (guardTop) "if(window.top!==window)return;" else "") +
                "var w=function(){var h=document.documentElement;if(!h)return false;$set return true};" +
                "if(!w()){var o=new MutationObserver(function(){if(w())o.disconnect()});o.observe(document,{childList:true})}})();"
        }
    }
}
