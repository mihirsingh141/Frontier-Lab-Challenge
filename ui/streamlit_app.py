"""Demo chat frontend. Talks to the API over HTTP only, never imports src/."""

import os
import time

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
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
            {"role": "assistant", "text": turn["answer"], "sources": sources_of(turn["findings"]), "note": note},
        ]
    st.session_state.history = history
    st.session_state.conversation_id = conversation_id


def sidebar() -> None:
    with st.sidebar:
        if st.button("New conversation", use_container_width=True):
            st.session_state.history = []
            st.session_state.conversation_id = None
        st.caption(f"Conversation: {st.session_state.conversation_id or 'not started'}")
        st.divider()
        conversations = past_conversations()
        if conversations:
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


def show(message: dict) -> None:
    # st.text and st.code: model output and record text are untrusted, so never render
    # them as markdown (no links, images or HTML from the data)
    with st.chat_message(message["role"]):
        st.text(message["text"])
        if message.get("sources"):
            with st.expander(f"Sources ({len(message['sources'])})"):
                for source in message["sources"]:
                    st.code(source, language=None)
        if message.get("note"):
            st.caption(message["note"])


def sources_of(findings: list[dict]) -> list[str]:
    seen = {}
    for finding in findings:
        for citation in finding["citations"]:
            seen[citation["record_id"]] = citation.get("url") or ""
    return [f"{record_id}  {url}".strip() for record_id, url in seen.items()]


def ask(question: str) -> dict | None:
    """Return the assistant message, or None after showing an error."""
    payload = {"question": question, "conversation_id": st.session_state.conversation_id}
    started = time.time()
    try:
        with st.spinner("Thinking..."):
            # Agent runs can take minutes, so allow a long timeout
            response = httpx.post(f"{API_URL}/reviews", json=payload, timeout=300)
            response.raise_for_status()
    except httpx.HTTPStatusError as error:
        code = error.response.status_code
        # 502 and 503 carry a message written for the user
        detail = error.response.json()["detail"] if code in (502, 503) else "Request rejected."
        st.error(f"HTTP {code}: {detail}")
        return None
    except httpx.HTTPError:
        st.error(f"Could not reach the API at {API_URL}. Is it running? (make api)")
        return None
    body = response.json()
    st.session_state.conversation_id = body["conversation_id"]
    note = f"{time.time() - started:.0f}s"
    if body["rejected_count"]:
        note += f" · {body['rejected_count']} claim(s) failed verification and were left out"
    return {"role": "assistant", "text": body["answer"], "sources": sources_of(body["findings"]), "note": note}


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
