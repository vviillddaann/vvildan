import logging
import threading
from collections.abc import Iterator
from unittest.mock import MagicMock, Mock
from urllib.parse import parse_qs

import pytest

from src.alerts import handler as alerts_handler
from src.alerts import service
from src.alerts.describe import ROOT, describe
from src.alerts.handler import (
    HOURLY_LIMIT,
    REPEAT_SECONDS,
    RETRY_SECONDS,
    AlertHandler,
    Throttle,
)
from src.config import Settings, get_settings

SECRET = "+7 999 123-45-67"


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(alerts_handler.time, "time", fake)
    return fake


@pytest.fixture
def restored_logging() -> Iterator[None]:
    """Remove the handlers that a test adds to the loggers the whole process shares."""
    targets = [logging.getLogger(), logging.getLogger("uvicorn")]
    before = [(target, list(target.handlers), target.propagate) for target in targets]
    yield
    for target, handlers, propagate in before:
        target.handlers = handlers
        target.propagate = propagate


def make_record(
    message: object,
    *args: object,
    path: str = "/usr/lib/python3/site-packages/library/module.py",
    error: BaseException | None = None,
) -> logging.LogRecord:
    exc_info = (type(error), error, error.__traceback__) if error else None
    return logging.LogRecord("test", logging.ERROR, path, 10, message, args, exc_info, "act")


def raise_in_project_code() -> None:
    try:
        Settings.parse_admin_ids(SECRET)
    except ValueError as error:
        raise RuntimeError(SECRET) from error


def collect_alerts() -> tuple[logging.Logger, AlertHandler, list[str]]:
    sent: list[str] = []
    alerts = AlertHandler("api on example.com", sent.append, Throttle())
    log = logging.Logger("alerts-test")
    log.addHandler(alerts)
    return log, alerts, sent


def fail_to_do_it(log: logging.Logger) -> None:
    # The alert names the line that logged, so a repeated error has to come from one line.
    log.error("Could not do %s", "it")


def test_one_error_gives_one_alert_until_the_repeat_time_passes(clock: Clock) -> None:
    log, alerts, sent = collect_alerts()

    fail_to_do_it(log)
    fail_to_do_it(log)
    log.warning("Not an error %s", "at all")
    alerts.flush()

    assert len(sent) == 1
    assert sent[0].startswith("api on example.com\nERROR in alerts-test\n")
    assert "Could not do %s" in sent[0]
    clock.now += REPEAT_SECONDS
    fail_to_do_it(log)
    alerts.flush()

    assert len(sent) == 2
    assert sent[1].endswith("Held back since the last alert: 1")


def test_different_errors_are_capped_each_hour(clock: Clock) -> None:
    throttle = Throttle()
    errors = map(str, range(HOURLY_LIMIT + 3))

    admitted = [throttle.admit(error) for error in errors]

    assert admitted[:HOURLY_LIMIT] == [0 for _ in range(HOURLY_LIMIT)]
    assert admitted[HOURLY_LIMIT:] == [None, None, None]
    clock.now += 3600
    assert throttle.admit("another error") == 3


def test_a_restarted_service_does_not_repeat_an_alert(tmp_path, clock: Clock) -> None:
    state = tmp_path / "alerts.json"

    assert Throttle(state).admit("the bot stopped") == 0
    assert Throttle(state).admit("the bot stopped") is None

    clock.now += REPEAT_SECONDS

    assert Throttle(state).admit("the bot stopped") == 0


def test_a_damaged_state_file_does_not_stop_alerts(tmp_path) -> None:
    state = tmp_path / "alerts.json"
    state.write_text("not JSON")

    assert Throttle(state).admit("error") == 0


def test_an_alert_leaves_out_log_arguments_and_exception_messages() -> None:
    try:
        raise_in_project_code()
    except RuntimeError as error:
        record = make_record("Could not notify user %s", SECRET, error=error)

    alert = describe(record)

    assert SECRET not in alert
    assert "999" not in alert
    assert "Could not notify user %s" in alert
    assert "library/module.py:10 act" in alert
    assert "RuntimeError <- ValueError" in alert
    assert "tests/test_alerts.py" in alert


def test_an_alert_shows_the_frames_of_project_code() -> None:
    try:
        Settings.parse_admin_ids(SECRET)
    except ValueError as error:
        record = make_record("Failed %s", 1, error=error)

    assert "  src/config.py:" in describe(record)


@pytest.mark.parametrize(
    "message",
    [f"Task failed: ValueError('{SECRET}')", ValueError(SECRET)],
)
def test_a_library_message_without_arguments_is_left_out(message: object) -> None:
    assert SECRET not in describe(make_record(message))


def test_our_message_without_arguments_is_kept() -> None:
    record = make_record("Bot stopped", path=f"{ROOT}/bot/main.py")

    assert describe(record) == "ERROR in test\nbot/main.py:10 act\nBot stopped"


def test_logging_an_error_does_not_wait_for_telegram() -> None:
    answered = threading.Event()
    sent: list[bool] = []
    # A send that lasts until Telegram "answers".
    send = Mock(side_effect=lambda alert: sent.append(answered.wait(10)))
    alerts = AlertHandler("api", send, Throttle())

    alerts.handle(make_record("Failed %s", 1))

    assert sent == []

    answered.set()
    alerts.flush()

    assert sent == [True]


def test_a_failed_send_is_logged_without_the_token(caplog: pytest.LogCaptureFixture) -> None:
    refuse = Mock(side_effect=OSError("https://api.telegram.org/bot123:secret/sendMessage"))
    alerts = AlertHandler("api", refuse, Throttle())

    alerts.handle(make_record("Failed %s", 1))
    alerts.flush()

    assert "Could not send an alert: OSError" in caplog.text
    assert "secret" not in caplog.text


def test_an_alert_that_did_not_arrive_is_sent_again_soon(clock: Clock) -> None:
    send = Mock(side_effect=[OSError("unreachable"), None])
    alerts = AlertHandler("api", send, Throttle())
    record = make_record("Failed %s", 1)

    alerts.handle(record)
    alerts.flush()
    alerts.handle(record)
    alerts.flush()

    assert send.call_count == 1

    clock.now += RETRY_SECONDS
    alerts.handle(record)
    alerts.flush()

    assert send.call_count == 2


def test_send_message_posts_to_the_telegram_bot_api(monkeypatch: pytest.MonkeyPatch) -> None:
    urlopen = MagicMock()
    monkeypatch.setattr(service, "urlopen", urlopen)

    service.send_message("123:abc", -100, "x" * 5000)

    assert urlopen.call_args.args == ("https://api.telegram.org/bot123:abc/sendMessage",)
    form = parse_qs(urlopen.call_args.kwargs["data"].decode())
    assert form == {"chat_id": ["-100"], "text": ["x" * service.MESSAGE_LIMIT]}


def test_alerts_are_off_without_a_chat_id(
    monkeypatch: pytest.MonkeyPatch,
    restored_logging: None,
) -> None:
    # A developer's .env may set it.
    monkeypatch.setattr(get_settings(), "ALERT_CHAT_ID", None)
    handlers = list(logging.getLogger().handlers)

    assert service.start_alerts("api") is False
    assert logging.getLogger().handlers == handlers


def test_errors_of_the_app_and_of_uvicorn_are_alerted_once(
    monkeypatch: pytest.MonkeyPatch,
    restored_logging: None,
) -> None:
    sent: list[tuple[int, str]] = []
    monkeypatch.setattr(get_settings(), "ALERT_CHAT_ID", -100)
    monkeypatch.setattr(
        service,
        "send_message",
        lambda token, chat_id, text: sent.append((chat_id, text)),
    )
    # As uvicorn configures it.
    logging.getLogger("uvicorn").propagate = False

    assert service.start_alerts("api", remember=False) is True
    logging.getLogger("src.somewhere").error("Failed %s", 1)
    logging.getLogger("uvicorn.error").error("Exception in ASGI application %s", 2)
    for alerts in logging.getLogger().handlers:
        alerts.flush()

    assert [chat_id for chat_id, _ in sent] == [-100, -100]
    assert "ERROR in src.somewhere" in sent[0][1]
    assert "ERROR in uvicorn.error" in sent[1][1]
    assert sent[0][1].startswith("api on labhealth.pro\n")
