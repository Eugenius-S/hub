package com.icons8.hub.mobile.hubview

/**
 * The page's own colour for the system bars: its `<meta name="theme-color">`, as a browser and the iOS window
 * (WKWebView.themeColor) take it. A WebView has no such property, so a script before the page watches the tags and tells
 * the window over its own channel each time the colour it means changes: another screen (the list's ground, a chat's), the
 * system's look (a tag per prefers-color-scheme), a theme switched on or off. Pure, so the JVM tests check it without a
 * WebView.
 */
object PageTheme {
    /** The name of the window's channel: window.hubTheme.postMessage(colour), from the hub's origin and main frame only. */
    const val CHANNEL = "hubTheme"

    /**
     * The colour the page means: the first theme-color tag whose media matches (or that has none), as the HTML standard picks
     * it; "" — none. Sent once at the start, then on a change of the tags or of the system's look; the same colour twice is
     * not sent again.
     */
    val SCRIPT = """
        (function () {
          if (window.top !== window || !window.$CHANNEL) return;
          var last = null;
          function colour() {
            var tags = document.querySelectorAll('meta[name="theme-color"]');
            for (var i = 0; i < tags.length; i++) {
              var m = tags[i].getAttribute('media');
              if (!m || matchMedia(m).matches) return (tags[i].getAttribute('content') || '').trim();
            }
            return '';
          }
          function tell() {
            var c = colour();
            if (c !== last) { last = c; window.$CHANNEL.postMessage(c); }
          }
          function watch() {
            tell();
            new MutationObserver(tell).observe(document.head || document.documentElement,
              { subtree: true, childList: true, attributes: true, attributeFilter: ['content', 'media', 'name'] });
          }
          matchMedia('(prefers-color-scheme: dark)').addEventListener('change', tell);
          if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', watch); else watch();
        })();
    """.trimIndent()

    /** The colour of a message: an opaque "#rrggbb" (what the hub's page writes), or null — the window keeps its own. */
    fun parse(text: String?): Int? = HubColor.parse(text?.trim())
}
