// Chat without a page reload. Progressive enhancement: with this script blocked or failing,
// the form still posts and the page reloads. It builds the passenger's bubble with
// textContent, and takes the next page only from our own /chat response, parsed (never run).
"use strict";

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || !form.classList.contains("composer")) return;
  const box = form.querySelector("textarea");
  const text = box.value.trim();
  event.preventDefault();
  if (!text) return;

  const thread = document.querySelector(".thread");
  const mine = document.createElement("div");
  mine.className = "turn-passenger";
  const who = document.createElement("strong");
  who.textContent = "You:";
  const line = document.createElement("p");
  line.textContent = text;
  mine.append(who, line);
  const waiting = document.createElement("div");
  waiting.className = "turn-agent thinking";
  waiting.setAttribute("role", "status");
  waiting.setAttribute("aria-label", "The assistant is replying");
  const tag = document.createElement("strong");
  tag.textContent = "NileAir assistant:";
  const dots = document.createElement("span");
  dots.className = "dots";
  dots.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
  waiting.append(tag, dots);
  thread.append(mine, waiting);

  const body = new URLSearchParams(new FormData(form));
  box.value = "";
  form.querySelectorAll("textarea, button, input").forEach((el) => { el.disabled = true; });
  try {
    const response = await fetch(form.action, { method: "POST", body, credentials: "same-origin" });
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const next = page.querySelector(".chat-layout");
    const current = document.querySelector(".chat-layout");
    if (!next || !current) throw new Error("not the chat page");
    current.replaceWith(document.importNode(next, true));
    document.querySelector("form.composer textarea")?.focus();
  } catch (error) {
    window.location.assign("/chat");
  }
});

// Enter sends, Shift+Enter makes a new line.
document.addEventListener("keydown", (event) => {
  const box = event.target;
  if (event.key === "Enter" && !event.shiftKey && box instanceof HTMLTextAreaElement && box.form?.classList.contains("composer")) {
    event.preventDefault();
    box.form.requestSubmit();
  }
});
