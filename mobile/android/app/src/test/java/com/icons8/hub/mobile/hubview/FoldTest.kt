package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The fold as the page gets it: the window's pixels become the WebView's CSS pixels, and only a half-open fold is told. */
class FoldTest {
    // density 2.5: the window is 2400 x 1800 px, a 100 px hinge
    private fun book(halfOpened: Boolean = true, viewX: Int = 0, viewWidth: Int = 2400) = Fold.state(
        vertical = true, halfOpened = halfOpened, left = 1150, top = 0, right = 1250, bottom = 1800,
        viewX = viewX, viewY = 0, viewWidth = viewWidth, viewHeight = 1800, density = 2.5f)

    @Test
    fun bookIsAVerticalFoldInCssPixels() {
        assertEquals(Fold.State("book", 460.0, 40.0), book())
    }

    @Test
    fun tabletopIsAHorizontalFold() {
        val s = Fold.state(vertical = false, halfOpened = true, left = 0, top = 1140, right = 1800, bottom = 1240,
            viewX = 0, viewY = 0, viewWidth = 1800, viewHeight = 2400, density = 2.5f)
        assertEquals(Fold.State("tabletop", 456.0, 40.0), s)
    }

    @Test
    fun theViewsOwnEdgeIsTheStartNotTheScreens() {
        // the view starts 100 px right of the window's left edge (a side bar): the fold is 100 px nearer to its edge
        assertEquals(Fold.State("book", 420.0, 40.0), book(viewX = 100, viewWidth = 2300))
    }

    @Test
    fun aFlatOrClosedPhoneHasNoFold() {
        assertNull(book(halfOpened = false))
    }

    @Test
    fun aFoldOutsideTheViewIsNotTold() {
        // a Split View window on one side of the hinge
        assertNull(book(viewX = 1300, viewWidth = 1100))
        assertNull(book(viewX = 0, viewWidth = 1100))
    }

    @Test
    fun aHingeOfNoWidthIsStillAFold() {
        // Pixel Fold: the fold hides nothing, its bounds are a line
        val s = Fold.state(vertical = true, halfOpened = true, left = 1038, top = 0, right = 1038, bottom = 2152,
            viewX = 0, viewY = 0, viewWidth = 2076, viewHeight = 2152, density = 2.4375f)
        assertEquals(Fold.State("book", 1038 / 2.4375, 0.0), s)
        // a line on the view's edge is no fold in it
        assertNull(Fold.state(true, true, 0, 0, 0, 100, 0, 0, 100, 100, 1f))
        assertNull(Fold.state(true, true, 100, 0, 100, 100, 0, 0, 100, 100, 1f))
    }

    @Test
    fun aHingeCutByTheViewsEdgeIsNotTold() {
        // a window whose edge runs through the hinge band: the page would get a negative start
        assertNull(book(viewX = 1200, viewWidth = 1200))   // the band 1150..1250 begins before the view
        assertNull(book(viewX = 0, viewWidth = 1200))      // and ends past it
        // wholly inside, touching the edge — a fold
        assertEquals(Fold.State("book", 0.0, 40.0), Fold.state(true, true, 1150, 0, 1250, 1800, 1150, 0, 1250, 1800, 2.5f))
    }

    @Test
    fun noDensityOrNoSizeIsNoFold() {
        assertNull(Fold.state(true, true, 10, 0, 20, 100, 0, 0, 100, 100, 0f))
        assertNull(Fold.state(true, true, 10, 0, 20, 100, 0, 0, 0, 100, 2f))
    }

    @Test
    fun theScriptOnlyWritesAndNamesNothingGlobal() {
        val js = Fold.write(Fold.State("book", 456.0, 40.0), guardTop = true)
        assertTrue(js, js.startsWith("(function(){if(window.top!==window)return;"))
        assertTrue(js, js.contains("setAttribute('data-hub-fold','book')"))
        assertTrue(js, js.contains("'--hub-fold-start','456px'"))
        assertTrue(js, js.contains("'--hub-fold-size','40px'"))
        // writes only: nothing it could call back, and no value it returns to this side
        for (bad in listOf("postMessage", "Capacitor", "messageHandlers", "androidBridge", "window.", "globalThis")) {
            assertFalse("$bad in $js", js.replace("window.top!==window", "").contains(bad))
        }
    }

    @Test
    fun noFoldTakesTheAttributeAndTheVariablesOff() {
        val js = Fold.write(null, guardTop = false)
        assertFalse(js, js.contains("window.top"))
        assertTrue(js, js.contains("removeAttribute('data-hub-fold')"))
        assertTrue(js, js.contains("removeProperty('--hub-fold-start')"))
        assertTrue(js, js.contains("removeProperty('--hub-fold-size')"))
    }

    @Test
    fun fractionsAreWrittenWithADotAndNoTail() {
        val js = Fold.write(Fold.State("book", 456.126, 40.5), guardTop = false)
        assertTrue(js, js.contains("'456.13px'"))
        assertTrue(js, js.contains("'40.5px'"))
    }
}
