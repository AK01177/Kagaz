"""Organization invite codes used for controlled workspace onboarding."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Enum, ForeignKey, Integer, String

try:
    from app.db.base import Base
    from app.models.membership import MembershipRole
except ImportError:
    from backend.app.db.base import Base
    from backend.app.models.membership import MembershipRole


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class OrganizationInvite(Base):
    """A revocable, role-scoped code for joining an organization."""

    __tablename__ = "organization_invites"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id = Column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code = Column(String(32), unique=True, nullable=False, index=True)
    role = Column(
        Enum(MembershipRole, name="membershiprole"),
        nullable=False,
        default=MembershipRole.SUBMITTER,
    )
    created_by = Column(String(36), ForeignKey("users.id"), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    max_uses = Column(Integer, nullable=True)
    uses_count = Column(Integer, nullable=False, default=0)
    is_revoked = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
