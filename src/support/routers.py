from typing import Annotated

from fastapi import APIRouter, Depends, Form, status

from src.auth.deps import get_current_user
from src.database import User
from src.support.schemas import SupportForm
from src.support.service import send_support_message

support_router = APIRouter(prefix="/api/support", tags=["Support"])


@support_router.post("", status_code=status.HTTP_202_ACCEPTED)
async def contact_support(
    form: Annotated[SupportForm, Form()],
    user: Annotated[User, Depends(get_current_user)],
) -> None:
    await send_support_message(user, form)
