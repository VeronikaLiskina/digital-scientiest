from fastapi import Depends

from app.models.user import User
from app.security.dependencies import current_user
from app.services.ai_configuration import ai_account_scope


async def personal_ai_account(user: User = Depends(current_user)):
    """Keep the authenticated identity across async work and to_thread calls."""
    with ai_account_scope(user.id):
        yield user
