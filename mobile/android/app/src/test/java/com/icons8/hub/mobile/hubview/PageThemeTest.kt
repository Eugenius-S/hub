package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The page's colour for the bars (its script is checked by mobile/test/pagetheme.test.mjs): what the window takes of a
 *  message, and the icons it puts over the colour. */
class PageThemeTest {
    @Test
    fun onlyAnOpaqueHexColourIsTaken() {
        assertEquals(0xFF1C1C1F.toInt(), PageTheme.parse("#1c1c1f"))
        assertEquals(0xFFF1F1F3.toInt(), PageTheme.parse(" #f1f1f3 "))   // the tag's content as written
        for (bad in listOf(null, "", "rgb(28, 28, 31)", "#1c1c1f80", "#fff", "transparent")) assertNull(bad ?: "null", PageTheme.parse(bad))
    }

    @Test
    fun theIconsAreDarkOnALightGroundWhateverTheSystemsLook() {
        // Clean's and the core's colours: the list's ground and a chat's, light and dark
        for (light in listOf("#ffffff", "#f1f1f3", "#f4f4f5")) assertEquals(light, true, PageTheme.darkInk(PageTheme.parse(light)!!))
        for (dark in listOf("#121214", "#1c1c1f", "#161619", "#000000")) assertEquals(dark, false, PageTheme.darkInk(PageTheme.parse(dark)!!))
        assertEquals(true, PageTheme.darkInk(PageTheme.parse("#808080")!!))    // the middle grey: black reads better
        assertEquals(false, PageTheme.darkInk(PageTheme.parse("#555555")!!))
    }
}
