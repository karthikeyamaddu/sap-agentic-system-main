from typing import List, Optional
from sqlalchemy.orm import Session
from database.models import Conversation, Message


class ConversationRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_conversations(self) -> List[Conversation]:
        """Return all conversations ordered by latest updated first."""
        return self.db.query(Conversation).order_by(Conversation.updated_at.desc()).all()

    def get_conversation(self, conversation_id: str) -> Optional[Conversation]:
        """Get a specific conversation by ID."""
        return self.db.query(Conversation).filter(Conversation.id == conversation_id).first()

    def create_conversation(self, title: str) -> Conversation:
        """Create a new conversation."""
        conv = Conversation(title=title)
        self.db.add(conv)
        self.db.commit()
        self.db.refresh(conv)
        return conv

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Message:
        """Add a message to an existing conversation."""
        msg = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            provider=provider,
            model=model,
        )
        self.db.add(msg)
        
        # Also touch the conversation updated_at
        conv = self.get_conversation(conversation_id)
        if conv:
            import datetime
            conv.updated_at = datetime.datetime.utcnow()
            
        self.db.commit()
        self.db.refresh(msg)
        return msg
