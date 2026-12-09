# The stores' listing of the phone app

What Google Play and the App Store show for the app, in English (the other languages are kept with the store accounts). The screenshots are made by
`mobile/tools/store_shots.py`, the icon and Play's feature graphic are in `play/`. The answers about data are in
`privacy.md` (the policy itself and the stores' forms, both from the code).

| Field | Limit | Value |
|---|---|---|
| Package / bundle id | | `com.icons8.hub.mobile` |
| Developer | | Icons8 LLC |
| Category | | Play: Productivity. App Store: Productivity, second Developer Tools |
| Price | | Free, no in-app purchases, no ads |
| Content rating | | Everyone / 4+: no user-generated content shared with others, no web browsing of the open web |
| Website, support | | https://github.com/icons8/hub |
| Privacy policy | | https://icons8.github.io/hub/privacy/ |

## English

**Name** (30): Hub by Icons8

**Subtitle** (App Store, 30): Run 100 sessions like 5

**Short description** (Play, 80): Run 100 Claude Code or Codex sessions like 5, the decisions on your phone

**Keywords** (App Store, 100): ai agents,coding agent,sessions,developer,automation,remote,dispatcher,llm,devops,tasks

**Promotional text** (App Store, 170): The hub keeps your sessions in order and hands the work out. The decisions now come to your phone: answer a card, follow the work, give the next task.

**Description** (4000):

Run 100 Claude Code or Codex sessions like 5.

Hub keeps them in order, hands the work out and brings you only the decisions: in your browser, in Telegram, and now in this app on your phone.

Hub by Icons8 is the phone app for Hub, the free and open-source dispatcher of AI coding sessions. The hub runs on your computer or your own server; the app connects your phone to it.

What you get on the phone
• Only the decisions. A question from a session arrives as a card with buttons and a notification. Answer with a tap or in your own words; the answer goes to the session that asked.
• One feed, with what needs you on top. Every session in one list; "Now" shows only what waits for you, what is new and what is working.
• A team, not a chat. Tell the hub's coordinator what you need in plain words, typed or dictated: it decides who does what, starts the right session and brings the result back.
• Files the agents made. Reports, screenshots and pages open right in the app.

Private by design
• Your hub stays on your computer, with your code and credentials. At home the app connects to it directly over Wi-Fi; elsewhere it goes through the Icons8 connection service, encrypted end to end: TLS from the phone to your hub, checked against your hub's key. The service cannot read your pages, messages or notifications.
• No account, no ads, no tracking.

Getting started
1. Set up Hub on your computer: github.com/icons8/hub
2. On the hub's page, open Settings → General → Phone and tap "Pair a phone".
3. Scan the QR code with the app or with the phone's camera.

The app works with a hub of your own; on its own it has nothing to show.

**What's new** (first test build): The first build of Hub for phones: pairing by a QR code, the hub's page, a notification when a session waits for you, a direct connection at home.

## Review notes (App Review, Play's app access)

The app needs a hub to pair with, and a pairing code lives two minutes. Test tracks (Play's internal testing,
TestFlight's internal testers) need no review access. Before a public release the reviewers need a way in — a demo hub
of ours and a way to hand them a fresh code; it is not built yet. Without a hub the first screen shows what the app is
and how to pair.

## The stores' data forms (from the code)

What the app sends off the phone: the hub's page, messages, voice, photos and files, and the push token — all to the
hub the person paired, over TLS from the phone to the hub, pinned to the hub's key (end to end: hub-connect only moves
the bytes). The hub passes the push token to hub-connect for each notification; hub-connect stores nothing
(connect/README.md); the cluster's gateway keeps a 3-day log of connections. No analytics, crash reporting, ads or tracking SDKs: the only third-party SDK is Firebase Cloud
Messaging on Android.

**Google Play — Data safety** (not shown while the app is only on internal testing, filled for the first open track):
- Does the app collect or share user data: Yes.
- Device or other IDs — collected (Firebase Cloud Messaging: the installation ID and the push token), not shared;
  required; purpose: App functionality; not processed ephemerally.
- App info and performance → Other app performance data — collected: the gateway in front of hub-connect logs each
  connection (the IP address, time, bytes, duration; for HTTPS the path without parameters and the User-Agent) and
  keeps it 3 days; not shared; required; purposes: App functionality, Fraud prevention, security and compliance.
  (Play has no data type of its own for an IP address; it is not used for location.)
- Nothing else: the page, messages, audio, photos and files are end to end encrypted to the person's own hub (Play's
  rule: such data is not declared); no location, contacts, personal info, financial info, app activity or crash logs.
- All data encrypted in transit: Yes. Users can request deletion: Yes (remove the hub in the app or delete the app;
  the developer e-mail of the listing; the gateway's log goes by itself after 3 days).
- Permissions declared: camera (QR and photos), microphone (voice messages), notifications, local network (the direct
  way at home).

**App Store — App Privacy**: Diagnostics → Other Diagnostic Data, Not Linked to You, purpose App Functionality: the
gateway's 3-day log of connections (IP address, time, bytes, duration). Nothing else is collected: the page and
everything typed go end to end to the person's own hub, and the push token reaches APNs (Apple's own service) and
hub-connect only in the moment of a notification, with nothing stored. No tracking (no App Tracking Transparency
prompt).

**Export compliance** (App Store): the app uses only the system's encryption (TLS, the Keychain, CryptoKit) — exempt
(`ITSAppUsesNonExemptEncryption` false).
