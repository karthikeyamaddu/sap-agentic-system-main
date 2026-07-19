from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.models import ConversationDTO, CreateConversationRequest, MessageDTO
from database.repository import ConversationRepository
from database.session import get_db

router = APIRouter(prefix="/conversations", tags=["History"])


def _to_dto(conv) -> ConversationDTO:
    return ConversationDTO(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at.isoformat() + "Z",
        updated_at=conv.updated_at.isoformat() + "Z",
        messages=[
            MessageDTO(
                id=m.id,
                conversation_id=m.conversation_id,
                role=m.role,
                content=m.content,
                timestamp=m.timestamp.isoformat() + "Z",
                provider=m.provider,
                model=m.model,
            )
            for m in conv.messages
        ],
    )


@router.get("", response_model=List[ConversationDTO])
def list_conversations(db: Session = Depends(get_db)):
    repo = ConversationRepository(db)
    return [_to_dto(c) for c in repo.get_conversations()]


@router.get("/{conversation_id}", response_model=ConversationDTO)
def get_conversation(conversation_id: str, db: Session = Depends(get_db)):
    repo = ConversationRepository(db)
    conv = repo.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return _to_dto(conv)


@router.post("", response_model=ConversationDTO)
def create_conversation(request: CreateConversationRequest, db: Session = Depends(get_db)):
    repo = ConversationRepository(db)
    conv = repo.create_conversation(title=request.title)
    return _to_dto(conv)
