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

st.set_page_config(page_title="Contract Review Assistant", page_icon="📄")
st.title("Contract Review Assistant")
st.caption("VA construction contracts. Every claim cites a record; claims that fail checks are not shown.")

# Streamlit reruns this script on every action, so the chat lives in session_state.
# This copy is only for display; the agent's memory is on the API side.
st.session_state.setdefault("history", [])  # dicts: role, text, sources, note
st.session_state.setdefault("conversation_id", None)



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


@st.fragment(run_every=2)
def wait_for_api() -> None:
    """Shown only while the API cannot be reached. make api-ui starts the UI first, and the
    API takes longer (containers, MCP server), so the first page load would otherwise show
    no conversations until the user clicked something. Only this fragment reruns."""
    if past_conversations() is None:
        st.caption("Waiting for the API… past conversations will appear here.")
    else:
        st.rerun()  # the whole page, so the list is drawn


def sidebar() -> None:
    with st.sidebar:
        if st.button("New conversation", use_container_width=True):
            st.session_state.history = []
            st.session_state.conversation_id = None
        st.caption(f"Conversation: {st.session_state.conversation_id or 'not started'}")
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


def stream_review(payload: dict, status, steps: list[dict]) -> dict:
    """Show each step as it arrives; return the final result."""
    # Steps can be far apart (a long model call), so only the wait between lines is capped
    timeout = httpx.Timeout(10, read=300)
    with httpx.stream("POST", f"{API_URL}/reviews/stream", json=payload, timeout=timeout) as response:
        if response.is_error:
            response.read()
            # 409, 502 and 503 carry a message written for the user
            known = response.status_code in (409, 502, 503)
            raise ReviewFailed(f"HTTP {response.status_code}: " + (response.json()["detail"] if known else "Request rejected."))
        for line in response.iter_lines():
            if not line:
                continue
            event = json.loads(line)
            if event["type"] == "step":
                steps.append(event)
                # Label left alone while running: changing it collapses the box in the browser
                status.markdown(step_line(event))
            elif event["type"] == "result":
                return event
            else:
                raise ReviewFailed(event["detail"])
    raise ReviewFailed("The API stopped before the answer was ready. See the API log.")


def ask(question: str) -> dict | None:
    """Return the assistant message, or None after showing an error."""
    payload = {"question": question, "conversation_id": st.session_state.conversation_id}
    started, steps = time.time(), []
    with st.chat_message("assistant"):
        # The hand-offs and tool calls, live, so a long answer shows where it has got to
        status = st.status("Working…", expanded=True)
        try:
            body = stream_review(payload, status, steps)
        except ReviewFailed as error:
            status.update(label="Stopped", state="error", expanded=False)
            st.error(str(error))
            return None
        except httpx.HTTPError:
            status.update(label="Stopped", state="error", expanded=False)
            st.error(f"Could not reach the API at {API_URL}. Is it running? (make api)")
            return None
        status.update(label=f"Done in {time.time() - started:.0f}s", state="complete", expanded=False)
    st.session_state.conversation_id = body["conversation_id"]
    note = f"{time.time() - started:.0f}s"
    if body["rejected_count"]:
        note += f" · {body['rejected_count']} claim(s) failed verification and were left out"
    return {
        "role": "assistant", "text": body["answer"], "sources": sources_of(body),
        "note": note, "steps": steps,
    }

sidebar()
for message in st.session_state.history:
    show(message)

question = st.chat_input("Ask about a contract", max_chars=1000) or st.session_state.pop("pending", None)
if question:
    user = {"role": "user", "text": question}
    show(user)
    reply = ask(question)
    # A failed turn is not kept, matching what the agent remembers
    if reply is not None:
        st.session_state.history += [user, reply]
        st.rerun()  # redraw, so a new conversation appears in the sidebar list
