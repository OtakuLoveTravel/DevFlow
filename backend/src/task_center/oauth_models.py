"""One-time grants. Neither the authorization code nor the access token is persisted."""
from sqlalchemy import Column, String, JSON, ForeignKey
from task_center.core.database import Base


class OAuthGrant(Base):
    __tablename__ = 'mcp_oauth_grants'
    code_hash = Column(String, primary_key=True)
    client_id = Column(String, nullable=False)
    redirect_uri = Column(String, nullable=False)
    resource = Column(String, nullable=False)
    challenge = Column(String, nullable=False)
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    session_hash = Column(String, nullable=False)
    scopes = Column(JSON, nullable=False)
    projects = Column(JSON, nullable=False)
    expires_at = Column(String, nullable=False)
    credential_id = Column(String, ForeignKey('agent_credentials.id'), unique=True)
