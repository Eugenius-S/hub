package com.icons8.hub.mobile.hubview

/**
 * How much of the window's bottom the keyboard really takes from the hub's page. The window is edge to edge and the
 * keyboard comes as an inset, so the page is padded by it — but some phones (a Xiaomi HyperOS one reported it) also
 * resize the window above the keyboard (adjustResize) and still report the inset: taken as it is, the keyboard
 * is subtracted twice and the page is a thin strip under the header with the black window below it.
 */
object Keyboard {
    /**
     * The padding at the page's bottom: the system bars, or what the keyboard covers still — its inset less what the
     * window already gave up ([shrunk]: the window's height without the keyboard minus its height now).
     */
    fun padding(bars: Int, ime: Int, shrunk: Int): Int = maxOf(bars, ime - maxOf(shrunk, 0))

    /** The window's height without the keyboard: remembered while none is up, kept while one is. */
    fun rest(known: Int, height: Int, ime: Int): Int = if (ime <= 0 || known <= 0) height else known
}
