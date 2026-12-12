"""Past conversations, for the UI's list. Continuing one is a normal POST /reviews with its id."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.dependencies import get_conversation_store
from app.models.conversation import ConversationDetail, ConversationList
from app.routers.reviews import token_usage
from src.handoff import build_handoff
from src.utils.checkpointer.conversation_store import ConversationStore

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=ConversationList)
async def list_conversations(
    limit: int = Query(50, ge=1, le=200), store: ConversationStore = Depends(get_conversation_store)
) -> ConversationList:
    return ConversationList(conversations=await store.recent(limit))


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: UUID, store: ConversationStore = Depends(get_conversation_store)
) -> ConversationDetail:
    # UUID in the path: a malformed id is a 422 before it reaches the database
    turns = await store.turns(str(conversation_id))
    if turns is None:
        raise HTTPException(404, "No conversation with that id.")
    used = turns[-1].tokens_used if turns else 0
    return ConversationDetail(id=str(conversation_id), turns=turns, usage=token_usage(used))


@router.get("/{conversation_id}/handoff")
async def get_handoff(
    conversation_id: UUID, store: ConversationStore = Depends(get_conversation_store)
) -> Response:
    """Notes to start a new thread from this one: its questions and verified findings, built
    from what was saved, so a model cannot add to them. Upload the file with the next thread's
    first message."""
    turns = await store.turns(str(conversation_id))
    if turns is None:
        raise HTTPException(404, "No conversation with that id.")
    title = turns[0].question if turns else ""
    return Response(
        build_handoff(title, turns), media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="handoff-{str(conversation_id)[:8]}.md"'},
    )
