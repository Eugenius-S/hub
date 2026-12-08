package com.icons8.hub.mobile.channel

import java.util.concurrent.TimeUnit
import okhttp3.Interceptor

/**
 * The longest a request tagged with it may wait for a byte: the page's stream (LoopbackProxy), whichever way it goes —
 * through the service or straight to the hub at home. The hub's stream says something every 15 s, so a longer silence
 * is a connection the network dropped without a word (a phone asleep, a NAT gone, home left): the call fails, the page
 * says it is reconnecting and its new stream starts with a whole snapshot. Every client that may carry the page's
 * stream has [interceptor]; an untagged request keeps its client's own limit.
 */
class Silence(val seconds: Long) {
    companion object {
        val interceptor = Interceptor { chain ->
            val s = chain.request().tag(Silence::class.java)
            if (s == null) chain.proceed(chain.request())
            else chain.withReadTimeout(s.seconds.toInt(), TimeUnit.SECONDS).proceed(chain.request())
        }
    }
}
