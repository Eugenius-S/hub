package com.icons8.hub.mobile.push

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlin.concurrent.thread

/**
 * FCM's door into the app (§3.7): a data message {kind, h} from the hub-connect service — opened and shown here, with
 * no network; a new token goes to every paired hub over its channel. A build without google-services.json has no
 * FCM: this service then never runs, and the settings say pushes are off (Telegram stays).
 */
class HubMessagingService : FirebaseMessagingService() {
    override fun onMessageReceived(message: RemoteMessage) {
        Pushes(this).receive(message.data["kind"], message.data["h"])
    }

    override fun onNewToken(token: String) {
        thread(name = "hub-push-register") { Pushes(this).register(token) }
    }
}
