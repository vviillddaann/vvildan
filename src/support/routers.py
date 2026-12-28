from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response, status
from fastapi.routing import APIRoute

from src.auth.deps import get_current_user, oauth2_scheme
from src.database import User
from src.support import limits
from src.support.schemas import SupportForm
from src.support.service import send_support_message


def _release_after_delivery(request: Request, user_id: int) -> None:
    """Free the user's place once the message is delivered, or now if it was refused."""
    delivery = getattr(request.state, "delivery", None)
    if delivery is None:
        limits.release(user_id)
    else:
        delivery.add_done_callback(lambda _: limits.release(user_id))


@contextmanager
def _place_among_pending(request: Request, user_id: int) -> Iterator[None]:
    limits.reserve(user_id)
    try:
        yield
    finally:
        _release_after_delivery(request, user_id)


class LimitedUploadRoute(APIRoute):
    """Refuse a message before its files are received.

    FastAPI reads a whole form before it resolves any dependency, so the sign-in and the
    limits are checked here, ahead of it.
    """

    def get_route_handler(self) -> Callable:
        answer = super().get_route_handler()

        async def check_first(request: Request) -> Response:  # noqa: WPS430
            user = await get_current_user(await oauth2_scheme(request))
            with _place_among_pending(request, user.id):
                return await answer(request)

        return check_first


support_router = APIRouter(
    prefix="/api/support",
    tags=["Support"],
    route_class=LimitedUploadRoute,
)


@support_router.post("", status_code=status.HTTP_202_ACCEPTED)
async def contact_support(
    request: Request,
    form: Annotated[SupportForm, Form()],
    user: Annotated[User, Depends(get_current_user)],
) -> None:
    request.state.delivery = await send_support_message(user, form)
