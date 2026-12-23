// The ears of voice control: the microphone of this browser → OpenAI over WebRTC (the hub passes only the offer and the
// answer, modules/web/diveweb.py), and what comes back through the hub: words as they are said, the finished phrase, the plan
// of the small model for it. The first sound is found here, on the sound itself: the words come two seconds later.
import { post } from "/static/js/api.js";

const QUIET = 700;     // ms without sound: the person stopped speaking
const LOUD = 0.012;    // the least level taken for speech, over a floor that follows the room
const TICK = 30;       // ms between looks at the level

async function offer(pc) {
  await pc.setLocalDescription(await pc.createOffer());
  if (pc.iceGatheringState !== "complete") {
    await new Promise((ok) => {
      pc.addEventListener("icegatheringstatechange", () => { if (pc.iceGatheringState === "complete") ok(); });
      setTimeout(ok, 1500);
    });
  }
  return pc.localDescription.sdp;
}

// on: { speech(start), live(text), final(text), plan({no, steps}), over(why) }
export function createEars(on) {
  let pc = null, stream = null, sound = null, timer = 0, run = "", speaking = false, gone = false, until = 0;

  function listen() {
    sound = new AudioContext();
    const look = sound.createAnalyser(), buf = new Float32Array(look.fftSize = 1024);
    sound.createMediaStreamSource(stream).connect(look);
    let floor = 0.004, loud = 0, last = 0;
    timer = setInterval(() => {
      if (!stream.getAudioTracks()[0]?.enabled) return;
      look.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += v * v;
      const level = Math.sqrt(sum / buf.length), now = performance.now();
      until = now;
      if (level > Math.max(LOUD, floor * 3)) {
        last = now;
        if (!speaking && ++loud >= 2) { speaking = true; on.speech(true); }
      } else {
        loud = 0;
        if (!speaking) floor = floor * 0.98 + level * 0.02;
        if (speaking && now - last > QUIET) { speaking = false; on.speech(false); }
      }
    }, TICK);
  }

  async function follow() {
    for (let after = 0; !gone;) {
      let r;
      try { r = await (await fetch(`/api/dive/events?run=${run}&after=${after}`)).json(); }
      catch { await new Promise((ok) => setTimeout(ok, 1000)); continue; }   // the page's server restarts: the hub says whether it is over
      if (gone) return;
      after = r.next ?? after;
      for (const e of r.events || []) {
        if (e.k === "live") on.live(e.text);
        else if (e.k === "final") on.final(e.text);
        else if (e.k === "plan") on.plan(e);
      }
      if (r.over || !r.events) return on.over(r.over || "failed");
    }
  }

  return {
    // called inside a press: the microphone is asked for before anything else
    async start() {
      gone = false;
      if (!window.isSecureContext) return "https";   // a page over plain http has no microphone at all
      if (!navigator.mediaDevices?.getUserMedia || !window.RTCPeerConnection) return "browser";
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
      catch (e) { return e?.name === "NotAllowedError" ? "mic_denied" : "mic_none"; }
      if (gone) { this.stop(); return "off"; }
      pc = new RTCPeerConnection();
      pc.addTrack(stream.getAudioTracks()[0], stream);   // its own voice comes back on a track of its own: never played
      pc.createDataChannel("oai-events");
      const r = await post("/api/dive/start", { sdp: await offer(pc) });
      if (gone) { if (r.data?.run) post("/api/dive/stop", { run: r.data.run }); return "off"; }
      if (r.error) return r.data?.why || "failed";
      run = r.data.run;
      await pc.setRemoteDescription({ type: "answer", sdp: r.data.sdp });
      pc.addEventListener("connectionstatechange", () => { if (!gone && ["failed", "closed"].includes(pc.connectionState)) on.over("network"); });
      listen();
      follow();
      return "";
    },
    until: () => until,   // the sound up to this moment has been looked through
    ask: (no, text, ctx) => post("/api/dive/ask", { run, no, text, ctx }),
    // the strip cannot be seen: nothing is heard
    hear(yes) { const track = stream?.getAudioTracks()[0]; if (track) track.enabled = yes; if (!yes && speaking) { speaking = false; on.speech(false); } },
    stop() {
      gone = true;
      clearInterval(timer); sound?.close().catch(() => {}); sound = null; speaking = false;
      for (const track of stream?.getTracks() || []) track.stop();
      pc?.close();
      if (run) post("/api/dive/stop", { run });
      stream = pc = null; run = "";
    },
  };
}
