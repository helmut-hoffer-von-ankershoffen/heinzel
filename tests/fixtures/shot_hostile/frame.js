// A sandboxed frame from an address of hz: a call that asks another server for its own address, and WebTransport.
try {
  const call = new RTCPeerConnection({ iceServers: [{ urls: "stun:127.0.0.1:__UDP__" }] });
  call.createDataChannel("x");
  call.createOffer().then((offer) => call.setLocalDescription(offer));
} catch {}
try {
  new WebTransport("https://127.0.0.1:__UDP__/").ready.catch(() => {});
} catch {}
