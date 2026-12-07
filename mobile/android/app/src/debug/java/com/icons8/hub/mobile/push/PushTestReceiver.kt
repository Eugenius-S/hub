package com.icons8.hub.mobile.push

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * A debug build only (src/debug): a push delivered by `adb shell am broadcast -a com.icons8.hub.mobile.TEST_PUSH
 * -n com.icons8.hub.mobile/.push.PushTestReceiver --es kind alert --es h <blob>` takes the same path as one from FCM.
 * The release build has no such door.
 */
class PushTestReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val r = goAsync()
        Thread {
            try {
                Pushes(context).receive(intent.getStringExtra("kind"), intent.getStringExtra("h"))
            } finally {
                r.finish()
            }
        }.start()
    }
}
