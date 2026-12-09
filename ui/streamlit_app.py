"""Demo chat frontend. Talks to the API over HTTP only, never imports src/."""

import os

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

st.title("Contract Review Assistant")

# Streamlit reruns this script on every action, so the chat lives in session_state.
# This copy is only for display; the agent's memory is on the API side.
st.session_state.setdefault("history", [])
st.session_state.setdefault("conversation_id", None)

if st.sidebar.button("New conversation"):
    st.session_state.history = []
    st.session_state.conversation_id = None


def show(role: str, text: str) -> None:
    # st.text: model output is untrusted, so don't render it as markdown
    with st.chat_message(role):
        st.text(text)


def ask(question: str) -> str | None:
    """Return the answer, or None after showing an error."""
    payload = {"question": question, "conversation_id": st.session_state.conversation_id}
    try:
        with st.spinner("Reviewing..."):
            # Agent runs can take minutes, so allow a long timeout
            response = httpx.post(f"{API_URL}/reviews", json=payload, timeout=300)
            response.raise_for_status()
    except httpx.HTTPStatusError as error:
        code = error.response.status_code
        # 502 and 503 carry a message written for the user
        detail = error.response.json()["detail"] if code in (502, 503) else "Request rejected."
        st.error(f"HTTP {code}: {detail}")
    except httpx.HTTPError:
        st.error(f"Could not reach the API at {API_URL}. Is it running?")
    else:
        body = response.json()
        st.session_state.conversation_id = body["conversation_id"]
        return body["answer"]
    return None


for role, text in st.session_state.history:
    show(role, text)

if question := st.chat_input("Ask about a contract", max_chars=1000):
    show("user", question)
    answer = ask(question)
    # A failed turn is not kept, matching what the agent remembers
    if answer is not None:
        show("assistant", answer)
        st.session_state.history += [("user", question), ("assistant", answer)]
