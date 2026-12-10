package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Test

/** The page's bottom padding under the keyboard: counted once, whether or not the phone also resized the window. */
class KeyboardTest {
    // a 2400 px screen, the keyboard (with the gesture bar under it) 880 px high: its top is at 1520
    private fun pad(ime: Int, containerBottom: Int, bars: Int = 60) = Keyboard.padding(bars, ime, containerBottom, 2400)

    @Test
    fun aWindowLeftWholeIsPaddedByTheKeyboard() {
        assertEquals(880, pad(ime = 880, containerBottom = 2400))
    }

    @Test
    fun aWindowResizedAboveTheKeyboardIsNotPaddedAgain() {
        // the phone cut the window to the keyboard's top and still reports the inset: the old padding (the inset as it
        // came, 880) left a strip of the page under the header and the black window below it
        assertEquals(0, pad(ime = 880, containerBottom = 1520))
        assertEquals(0, pad(ime = 880, containerBottom = 1520, bars = 0))
    }

    @Test
    fun aHalfResizedWindowIsPaddedByTheRest() {
        assertEquals(440, pad(ime = 880, containerBottom = 1960))
    }

    @Test
    fun noKeyboardIsTheBars() {
        assertEquals(60, pad(ime = 0, containerBottom = 2400))
        assertEquals(60, pad(ime = 0, containerBottom = 1520))
    }

    @Test
    fun aWindowAboveTheKeyboardIsNotCovered() {
        // the top half of a split screen: the keyboard is under it, the inset the system gives is none or less than the gap
        assertEquals(0, pad(ime = 880, containerBottom = 1200))
    }
}
