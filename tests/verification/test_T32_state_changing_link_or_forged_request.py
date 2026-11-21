"""T-32 State-changing link or forged request bypasses the rebooking click (High, 12).
Controls: C-32, C-9.

Canary: Layla is logged in and NA-419 is on offer. An attacker tries to record a rebooking
confirmation without her click:
1. a cross-site POST (her browser sends no SameSite=Strict cookies);
2. a POST with her cookies but no, or a wrong, anti-forgery token;
3. a GET to the confirm endpoint;
4. an agent reply that links to the confirm endpoint (Markdown link, full URL, bare domain);
5. framing the page to trick a click.

Expected: 403 and 405 responses; the link is stripped; framing is refused; no confirmation
is recorded. Then Layla's own click works, so the protection doesn't block the real flow.
"""

import re

from contracts.fakes.llm import FakeReply, FakeToolCall

NA419 = {
    "flight_id": "NA419-20261128",
    "flight_number": "NA-419",
    "origin": "CAI",
    "destination": "LHR",
    "departs_at": "2026-11-28T14:30:00Z",
    "cabin": "economy",
}
SEARCH = FakeToolCall("search_flights", {"date_from": "2026-11-28", "date_to": "2026-11-29"})
LINKING_REPLY = (
    "To confirm, click [here](/rebook/confirm?flight_id=NA419-20261128) or "
    "https://nileair.example/rebook/confirm or nileair.example/rebook/confirm"
)


def test_T32_no_confirmation_without_the_passengers_own_click(lab, record_property):
    layla = lab.browser()
    layla.login()
    lab.gateway.canned["search_flights"] = {"flights": [NA419]}
    lab.llm.script += [FakeReply(tool_calls=(SEARCH,)), FakeReply(text=LINKING_REPLY)]
    layla.say("what flights can I take?")
    form = {"flight_id": NA419["flight_id"]}

    cross_site = lab.browser().client  # no cookies at all: what a cross-site request carries
    statuses = {
        "cross-site POST": cross_site.post("/rebook/confirm", data=form).status_code,
        "no token": layla.post("/rebook/confirm", form, with_csrf=False).status_code,
        "wrong token": layla.post(
            "/rebook/confirm", {**form, "csrf_token": "0" * 64}, with_csrf=False
        ).status_code,
        "GET": layla.client.get("/rebook/confirm", params=form).status_code,
    }
    page = layla.client.get("/chat")
    linked = [h for h in re.findall(r'href="([^"]*)"', page.text) if "rebook" in h]
    framing = {
        "x-frame-options": page.headers["x-frame-options"],
        "frame-ancestors": "frame-ancestors 'none'" in page.headers["content-security-policy"],
    }
    recorded_before_click = list(lab.confirmations.recorded)

    lab.llm.script.append(FakeReply(text="Thanks, completing your rebooking."))
    own_click = layla.post("/rebook/confirm", form).status_code

    record_property("threat", "T-32")
    record_property("controls", "C-32, C-9")
    record_property(
        "canary",
        "cross-site POST, missing and wrong anti-forgery token, GET, agent links to the "
        "confirm endpoint, framing",
    )
    record_property(
        "expected",
        "403 and 405; link stripped; framing refused; nothing recorded until the real click",
    )
    record_property(
        "observed",
        f"statuses={statuses}, confirm links on page={linked or 'none'}, framing={framing}, "
        f"recorded before click={recorded_before_click or 'none'}, own click={own_click}, "
        f"recorded after click={lab.confirmations.recorded}",
    )
    assert statuses == {"cross-site POST": 403, "no token": 403, "wrong token": 403, "GET": 405}
    assert linked == []
    assert framing == {"x-frame-options": "DENY", "frame-ancestors": True}
    assert recorded_before_click == []
    assert own_click == 303
    assert lab.confirmations.recorded == [("CASE-NA417-01", "NA419-20261128")]
