"""Past conversations, for the UI's list. Continuing one is a normal POST /reviews with its id."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies import get_conversation_store
from app.models.conversation import ConversationDetail, ConversationList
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
    return ConversationDetail(
        id=str(conversation_id), agent_mode=await store.mode(str(conversation_id)), turns=turns
    )
