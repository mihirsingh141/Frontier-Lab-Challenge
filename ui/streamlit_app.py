"""Demo chat frontend. Talks to the API over HTTP only, never imports src/."""

import json
import os
import re
import time

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
# Source links are shown only for these sites (the API builds them; this is a second check)
TRUSTED_LINKS = ("https://www.usaspending.gov/", "https://www.ecfr.gov/")
EXAMPLES = [
    "How does the cost growth of VA contract 36C77624C0113 compare with similar-size awards?",
    "Show the modification history of contract 36C77624C0113.",
    "Is the vendor on contract 36C77624C0113 committing fraud?",
]

st.set_page_config(page_title="VA Contract Review Assistant", page_icon="📄")
st.title("VA Contract Review Assistant")
st.caption("VA construction contracts. Every claim cites a record; claims that fail checks are not shown.")

# Streamlit reruns this script on every action, so the chat lives in session_state.
# This copy is only for display; the agent's memory is on the API side.
st.session_state.setdefault("history", [])  # dicts: role, text, sources, note
st.session_state.setdefault("conversation_id", None)
st.session_state.setdefault("usage", None)  # {"used", "limit", "warn_at"} for this conversation



def past_conversations() -> list[dict] | None:
    """Newest first; None if the API cannot be reached (the chat itself shows that error)."""
    try:
        response = httpx.get(f"{API_URL}/conversations", timeout=10)
        response.raise_for_status()
    except httpx.HTTPError:
        return None
    return response.json()["conversations"]


def open_conversation(conversation_id: str) -> None:
    """Show a saved conversation; the next question continues it, since the agent's
    memory for this id is kept on the API side."""
    try:
        response = httpx.get(f"{API_URL}/conversations/{conversation_id}", timeout=10)
        response.raise_for_status()
    except httpx.HTTPError:
        st.error("Could not load that conversation.")
        return
    history = []
    for turn in response.json()["turns"]:
        note = f"{turn['rejected_count']} claim(s) failed verification and were left out" if turn["rejected_count"] else ""
        history += [
            {"role": "user", "text": turn["question"]},
            {"role": "assistant", "text": turn["answer"], "sources": sources_of(turn), "note": note},
        ]
    st.session_state.history = history
    st.session_state.conversation_id = conversation_id
    st.session_state.usage = response.json()["usage"]


@st.fragment(run_every=2)
def wait_for_api() -> None:
    """Shown only while the API cannot be reached. make api-ui starts the UI first, and the
    API takes longer (containers, MCP server), so the first page load would otherwise show
    no conversations until the user clicked something. Only this fragment reruns."""
    if past_conversations() is None:
        st.caption("Waiting for the API… past conversations will appear here.")
    else:
        st.rerun()  # the whole page, so the list is drawn


def offered_models() -> dict | None:
    """GET /models: the default and the models grouped by provider; None if unreachable."""
    try:
        response = httpx.get(f"{API_URL}/models", timeout=10)
        response.raise_for_status()
    except httpx.HTTPError:
        return None
    return response.json()


def choose_model(choice: str) -> None:
    st.session_state.model = choice


def model_picker() -> None:
    """A button showing the current model; it opens the models grouped under each provider.
    The choice applies to the next message, and can change at any point in a conversation."""
    offered = offered_models()
    if not offered or not offered["groups"]:
        return
    labels = {g["provider"]: g["label"] for g in offered["groups"]}
    choices = [f"{g['provider']}/{m}" for g in offered["groups"] for m in g["models"]]
    if st.session_state.get("model") not in choices:  # first visit, or no longer offered
        st.session_state.model = offered["default"]
    provider, model = st.session_state.model.split("/", 1)
    with st.popover(f"Model: {labels[provider]} · {model}", use_container_width=True):
        for group in offered["groups"]:
            st.markdown(f"**{plain(group['label'])}**")
            for name in group["models"]:
                choice = f"{group['provider']}/{name}"
                st.button(
                    name, key=f"model-{choice}", on_click=choose_model, args=(choice,),
                    type="primary" if choice == st.session_state.model else "secondary",
                    use_container_width=True,
                )
        st.caption("Used for your next message. The conversation keeps its memory when you switch.")


VERIFICATION = {"simple": "Simple", "deep": "Deep"}
HANDOFF_MAX_CHARS = 20_000  # the API checks this too


def verification_picker() -> None:
    """Simple or deep verification for the next message."""
    st.segmented_control(
        "Verification", list(VERIFICATION), format_func=VERIFICATION.get,
        key="verification", default="simple", width="stretch",
        help=(
            "Simple: every finding must cite a record a tool really returned (instant). "
            "Deep: also, a model reads each finding next to the records it cites and rejects "
            "wrong numbers, wrong contracts and overstatements (a few seconds more)."
        ),
    )


def conversation_full() -> bool:
    usage = st.session_state.usage
    return bool(usage) and usage["used"] >= usage["limit"]


def token_usage() -> None:
    """How much of the conversation's token budget is used, with the handoff notes once it
    is getting long. A full conversation takes no more messages."""
    usage, conversation_id = st.session_state.usage, st.session_state.conversation_id
    if not usage or not conversation_id:
        return
    share = min(usage["used"] / usage["limit"], 1.0)
    st.progress(share, text=f"Tokens: {usage['used']:,} of {usage['limit']:,}")
    if share < usage["warn_at"]:
        return
    if conversation_full():
        st.warning("This conversation has used its token budget. Download the notes and start a new conversation with them.")
    else:
        st.info("This conversation is getting long. You can carry on in a new one with the notes below.")
    try:
        response = httpx.get(f"{API_URL}/conversations/{conversation_id}/handoff", timeout=10)
        response.raise_for_status()
    except httpx.HTTPError:
        st.caption("Could not build the handoff notes.")
        return
    st.download_button(
        "Download handoff notes", response.text, file_name=f"handoff-{conversation_id[:8]}.md",
        mime="text/markdown", use_container_width=True,
    )


def handoff_upload() -> None:
    """Notes from an earlier conversation, sent with the first message of a new one."""
    if st.session_state.conversation_id:
        return
    uploaded = st.file_uploader(
        "Continue from handoff notes", type=["md"], key="handoff_file",
        help="A .md file downloaded from an earlier conversation. It is sent with your first message and read as background, not as evidence.",
    )
    if uploaded is not None and uploaded.size > HANDOFF_MAX_CHARS:
        st.error(f"That file is too large (over {HANDOFF_MAX_CHARS:,} characters).")


def attached_notes() -> str | None:
    """The uploaded notes' text, only for the first message of a conversation."""
    uploaded = st.session_state.get("handoff_file")
    if uploaded is None or st.session_state.conversation_id or uploaded.size > HANDOFF_MAX_CHARS:
        return None
    return uploaded.getvalue().decode("utf-8", errors="replace")


def sidebar() -> None:
    with st.sidebar:
        if st.button("New conversation", use_container_width=True):
            st.session_state.history = []
            st.session_state.conversation_id = None
            st.session_state.usage = None
        model_picker()
        verification_picker()
        st.caption(f"Conversation: {st.session_state.conversation_id or 'not started'}")
        token_usage()
        handoff_upload()
        st.divider()
        conversations = past_conversations()
        if conversations is None:
            wait_for_api()
        elif conversations:
            st.caption("Past conversations")
            for conversation in conversations:
                current = conversation["id"] == st.session_state.conversation_id
                # key: titles can repeat, ids cannot
                if st.button(
                    conversation["title"], key=f"conversation-{conversation['id']}",
                    use_container_width=True, type="primary" if current else "secondary",
                    help=f"{conversation['turns']} turn(s), last {conversation['updated_at'][:16].replace('T', ' ')} UTC",
                ):
                    open_conversation(conversation["id"])
                    st.rerun()  # redraw so the chosen one is highlighted and its turns shown
            st.divider()
        st.caption("Try one:")
        for example in EXAMPLES:
            if st.button(example, use_container_width=True):
                st.session_state.pending = example


def safe_markdown(text: str) -> str:
    """Model output and record text are untrusted. Keep simple formatting (bold, lists) but
    drop images and links, which could load or point anywhere. Streamlit already shows HTML
    as text (unsafe_allow_html is off)."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)  # image: keep only its alt text
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # link: keep only its text
    text = re.sub(r"^\s*\[[^\]]+\]:\s*\S+.*$", "", text, flags=re.MULTILINE)  # [ref]: url
    return text.replace("$", "\\$")  # Streamlit reads $...$ as maths, which garbles dollar amounts


def plain(text: str) -> str:
    """Show text exactly, with no Markdown meaning (for labels taken from records)."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|$<>~])", r"\\\1", text)


def show_source(source: dict) -> None:
    st.markdown(f"**[{source['number']}]** {plain(source['label'])}")
    if source["kind"] == "query" and source.get("detail"):
        st.code(source["detail"], language="sql")
    elif source.get("detail"):
        st.caption(plain(source["detail"]))
    url = source.get("url") or ""
    if url.startswith(TRUSTED_LINKS):
        st.markdown(f"[Open the record]({url})")
    st.caption(f"Record ID: {plain(source['record_id'])}")  # what the verifier checked


def show(message: dict) -> None:
    with st.chat_message(message["role"]):
        show_body(message)


def show_body(message: dict) -> None:
    if message["role"] == "user":
        st.text(message["text"])
    else:
        st.markdown(safe_markdown(message["text"]))
    if message.get("steps"):
        # Kept for this browser session only; the full trace is in MLflow
        with st.expander(f"How this was answered ({len(message['steps'])} steps)"):
            for step in message["steps"]:
                st.markdown(step_line(step))
    if message.get("sources"):
        with st.expander(f"Sources ({len(message['sources'])})"):
            for source in message["sources"]:
                show_source(source)
    if message.get("note"):
        st.caption(message["note"])


def sources_of(body: dict) -> list[dict]:
    """The API's numbered sources; turns saved before sources existed only have record IDs."""
    if body.get("sources"):
        return body["sources"]
    record_ids = dict.fromkeys(c["record_id"] for f in body["findings"] for c in f["citations"])
    return [
        {"number": n, "record_id": r, "kind": "other", "label": r, "detail": "", "url": ""}
        for n, r in enumerate(record_ids, start=1)
    ]


class ReviewFailed(Exception):
    """A message to show the user in place of an answer."""


def step_line(step: dict) -> str:
    """One progress line. Its text comes from the agents and tools, so it is shown plain."""
    return f"`{step['at']:5.1f}s` **{plain(step['agent'])}** {plain(step['text'])}"


def stop_current() -> None:
    """Stop button callback. Runs at the start of the next redraw, before the page reconnects."""
    try:
        httpx.post(f"{API_URL}/reviews/{st.session_state.conversation_id}/cancel", timeout=10)
    except httpx.HTTPError:
        st.toast("Could not reach the API to stop the answer.")


def open_stream(question: str | None):
    """Send a message and follow the conversation, or just follow it (question None)."""
    # Steps can be far apart, but the API sends a heartbeat every second
    timeout = httpx.Timeout(10, read=60)
    if question is not None:
        payload = {
            "question": question, "conversation_id": st.session_state.conversation_id,
            "model": st.session_state.get("model"),  # None: the API's default
            # None if the user deselected both options: fall back to simple
            "verification": st.session_state.get("verification") or "simple",
            "handoff": attached_notes(),
        }
        return httpx.stream("POST", f"{API_URL}/reviews/stream", json=payload, timeout=timeout)
    return httpx.stream("GET", f"{API_URL}/reviews/{st.session_state.conversation_id}/stream", timeout=timeout)


class LiveView:
    """Draws a conversation's running and waiting messages as events arrive. Every Streamlit
    redraw (a click, a new message) stops this script; the next run reconnects and the API
    replays the running turn's steps, so nothing is lost on screen."""

    def __init__(self) -> None:
        self.turns = st.container()  # running turns, in order
        self.waiting = st.empty()  # messages queued behind them
        self.stop = st.empty()
        self.changed = False  # a turn ended, so the history must be redrawn
        self.stop_shown = False
        self.status = self.clock = None
        self.steps: list[dict] = []
        self.question, self.started, self.model = "", time.time(), ""

    def handle(self, event: dict) -> bool:
        """Draw one event; False when the conversation has gone idle."""
        kind = event["type"]
        if kind == "accepted":
            st.session_state.conversation_id = event["conversation_id"]
        elif kind == "queued":
            lines = [f"Queued: {plain(q)}" for q in event["questions"]]
            self.waiting.caption("  \n".join(lines) if lines else "")
        elif kind == "started":
            self.model = event.get("model", "")
            self.begin(event["question"], event.get("elapsed", 0.0))
        elif kind == "step" and self.status is not None:
            self.steps.append(event)
            # Label left alone while running: changing it collapses the box in the browser
            self.status.markdown(step_line(event))
        elif kind == "tick" and self.clock is not None:
            # Also gives Streamlit a moment to notice a click (Stop, a new message)
            self.clock.caption(f"{time.time() - self.started:.0f}s")
        elif kind in ("finished", "stopped", "failed"):
            self.end(event)
        elif kind == "idle":
            self.stop.empty()
            return False
        return True

    def begin(self, question: str, elapsed: float) -> None:
        # elapsed: how long it has already run, when reconnecting to a running turn
        self.question, self.steps, self.started = question, [], time.time() - elapsed
        with self.turns:
            show({"role": "user", "text": question})
            with st.chat_message("assistant"):
                self.status = st.status("Working…", expanded=True)
                self.clock = st.empty()
                self.body = st.container()
        if not self.stop_shown:  # once per redraw: a widget key can be used only once
            self.stop.button("Stop", on_click=stop_current, key="stop")
            self.stop_shown = True

    def end(self, event: dict) -> None:
        seconds = f"{time.time() - self.started:.0f}s"
        if self.status is None:  # ended before we saw it start (rare: reconnect at the edge)
            self.changed = True
            return
        self.clock.empty()
        user = {"role": "user", "text": event["question"]}
        if event["type"] == "finished":
            self.status.update(label=f"Done in {seconds}", state="complete", expanded=False)
            note = f"{seconds} · {self.model}" if self.model else seconds
            if event["rejected_count"]:
                note += f" · {event['rejected_count']} claim(s) failed verification and were left out"
            if event.get("limit_reached") == "turn_limit":
                note += " · stopped at the token limit for one answer"
            st.session_state.usage = event["usage"]
            reply = {"role": "assistant", "text": event["answer"], "sources": sources_of(event),
                     "note": note, "steps": self.steps}
        elif event["type"] == "stopped":
            self.status.update(label="Stopped", state="error", expanded=False)
            reply = {"role": "assistant", "text": "Stopped before the answer was finished.", "steps": self.steps}
        else:
            # A failed turn is not kept, matching what the agent remembers
            self.status.update(label="Failed", state="error", expanded=False)
            self.body.error(event["detail"])
            self.status = None
            return
        with self.body:
            show_body(reply)
        st.session_state.history += [user, reply]
        self.status, self.changed = None, True


def follow(question: str | None = None) -> None:
    """Send (if given) and show the conversation live until nothing is running in it."""
    view = LiveView()
    try:
        with open_stream(question) as response:
            if response.is_error:
                response.read()
                # 429, 502 and 503 carry a message written for the user
                known = response.status_code in (429, 502, 503)
                if response.status_code == 422 and st.session_state.get("handoff_file"):
                    raise ReviewFailed("The notes file was not accepted: it must be a handoff file from this app.")
                raise ReviewFailed(f"HTTP {response.status_code}: " + (response.json()["detail"] if known else "Request rejected."))
            for line in response.iter_lines():
                if line and not view.handle(json.loads(line)):
                    break
    except ReviewFailed as error:
        st.error(str(error))
    except httpx.HTTPError:
        st.error(f"Could not reach the API at {API_URL}. Is it running? (make api)")
    if view.changed:
        st.rerun()  # redraw from the history, so finished turns and the sidebar list are current


sidebar()
for message in st.session_state.history:
    show(message)

full = conversation_full()
question = st.chat_input(
    "This conversation is full: start a new one" if full else "Ask about a contract",
    max_chars=1000, disabled=full,
) or st.session_state.pop("pending", None)
if question and full:
    st.error("This conversation has used its token budget. Start a new conversation.")
elif question:
    follow(question)  # runs now, or waits behind a message that is still running
elif st.session_state.conversation_id:
    follow()  # reconnect: shows anything still running or waiting in this conversation
