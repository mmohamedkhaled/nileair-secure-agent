// Guest-session proof-of-work (C-14). The only script in the web app, served only to the
// guest challenge page. It finds a counter whose SHA-256, taken with the server's signed
// challenge, starts with the required number of zero bits, then submits the form.
"use strict";

function leadingZeroBits(bytes) {
  let bits = 0;
  for (const byte of bytes) {
    if (byte === 0) {
      bits += 8;
      continue;
    }
    return bits + Math.clz32(byte) - 24;
  }
  return bits;
}

async function solve() {
  const form = document.getElementById("guest-form");
  const status = document.getElementById("pow-status");
  const challenge = form.dataset.challenge;
  const needed = Number(form.dataset.bits);
  const encoder = new TextEncoder();
  for (let counter = 0; ; counter += 1) {
    const data = encoder.encode(challenge + ":" + counter);
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
    if (leadingZeroBits(hash) >= needed) {
      form.elements.counter.value = String(counter);
      status.textContent = "Done. Starting your session...";
      form.submit();
      return;
    }
  }
}

solve();
