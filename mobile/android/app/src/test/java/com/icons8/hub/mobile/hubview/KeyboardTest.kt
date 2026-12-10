package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Test

/** The page's bottom padding under the keyboard: counted once, whether or not the phone also resized the window. */
class KeyboardTest {
    @Test
    fun aWindowLeftWholeIsPaddedByTheKeyboard() {
        assertEquals(880, Keyboard.padding(bars = 60, ime = 880, shrunk = 0))
    }

    @Test
    fun aWindowResizedAboveTheKeyboardIsNotPaddedTwice() {
        // the phone cut 880 px off the window and still reports a keyboard of 880: nothing is left to pad but the bars
        assertEquals(0, Keyboard.padding(bars = 0, ime = 880, shrunk = 880))
        assertEquals(60, Keyboard.padding(bars = 60, ime = 880, shrunk = 880))
    }

    @Test
    fun aHalfResizedWindowIsPaddedByTheRest() {
        assertEquals(300, Keyboard.padding(bars = 60, ime = 880, shrunk = 580))
    }

    @Test
    fun noKeyboardIsTheBarsAndAGrowingWindowChangesNothing() {
        assertEquals(60, Keyboard.padding(bars = 60, ime = 0, shrunk = 0))
        assertEquals(60, Keyboard.padding(bars = 60, ime = 0, shrunk = -200))
        assertEquals(880, Keyboard.padding(bars = 60, ime = 880, shrunk = -200))
    }

    @Test
    fun theHeightWithoutTheKeyboardIsKeptWhileOneIsUp() {
        assertEquals(2400, Keyboard.rest(known = 0, height = 2400, ime = 0))
        assertEquals(2400, Keyboard.rest(known = 2400, height = 1520, ime = 880))
        assertEquals(2400, Keyboard.rest(known = 2400, height = 2400, ime = 0))
        // a keyboard already up when the window began: the height seen is all there is
        assertEquals(1520, Keyboard.rest(known = 0, height = 1520, ime = 880))
    }
}
