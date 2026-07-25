from datetime import datetime
from typing import List, Dict, Any, Optional
from sqlmodel import Session, select
from app.models import OfflineMutation
from app.database import engine


class OfflineService:
    def __init__(self, user_id: int):
        self.user_id = user_id
    
    def queue_mutation(
        self,
        entity_type: str,
        entity_id: Optional[str],
        action: str,
        payload: Dict[str, Any]
    ) -> OfflineMutation:
        """Queue a mutation for later sync."""
        with Session(engine) as session:
            mutation = OfflineMutation(
                user_id=self.user_id,
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                payload=payload,
            )
            session.add(mutation)
            session.commit()
            session.refresh(mutation)
            return mutation
    
    def get_pending_mutations(self) -> List[OfflineMutation]:
        """Get all pending mutations."""
        with Session(engine) as session:
            return session.exec(
                select(OfflineMutation)
                .where(OfflineMutation.user_id == self.user_id)
                .where(OfflineMutation.synced_at.is_(None))
                .order_by(OfflineMutation.created_at)
            ).all()
    
    def mark_synced(self, mutation_ids: List[int]):
        """Mark mutations as synced."""
        with Session(engine) as session:
            mutations = session.exec(
                select(OfflineMutation).where(OfflineMutation.id.in_(mutation_ids))
            ).all()
            
            for mutation in mutations:
                mutation.synced_at = datetime.utcnow()
                session.add(mutation)
            
            session.commit()
    
    def get_mutation_count(self) -> int:
        """Get count of pending mutations."""
        with Session(engine) as session:
            return session.exec(
                select(OfflineMutation)
                .where(OfflineMutation.user_id == self.user_id)
                .where(OfflineMutation.synced_at.is_(None))
            ).one()
