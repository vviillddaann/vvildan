from datetime import date

NOTIFICATION_MESSAGES = {
    "en": {
        "headline": "A new candidate matches your request(s):",
        "candidate": "Candidate: {candidate_name}",
        "date": "Date: {dates}",
        "comment": "Comment: {comment}",
        "instruction": "Click Open matches to view the candidate in the web app.",
        "button": "Open matches",
        "any_date": "any date",
        "no_end_date": "no end date",
        "match_headline": "A new match was found for your request:",
        "matched_with": "Matched with: {matched_name}",
        "match_instruction": "Click Open matches to view it in the web app.",
    },
    "ru": {
        "headline": "Новый кандидат подходит для ваших запросов:",
        "candidate": "Кандидат: {candidate_name}",
        "date": "Дата: {dates}",
        "comment": "Комментарий: {comment}",
        "instruction": ("Нажмите «Открыть совпадения», чтобы увидеть " "кандидата в приложении."),
        "button": "Открыть совпадения",
        "any_date": "любая дата",
        "no_end_date": "без даты окончания",
        "match_headline": "Найдено новое совпадение для вашего запроса:",
        "matched_with": "Совпадение с: {matched_name}",
        "match_instruction": ("Нажмите «Открыть совпадения», чтобы увидеть " "его в приложении."),
    },
    "id": {
        "headline": "Kandidat baru cocok dengan permintaan Anda:",
        "candidate": "Kandidat: {candidate_name}",
        "date": "Tanggal: {dates}",
        "comment": "Komentar: {comment}",
        "instruction": "Klik Buka kecocokan untuk melihat kandidat di aplikasi web.",
        "button": "Buka kecocokan",
        "any_date": "tanggal apa pun",
        "no_end_date": "tanpa tanggal akhir",
        "match_headline": "Kecocokan baru ditemukan untuk permintaan Anda:",
        "matched_with": "Cocok dengan: {matched_name}",
        "match_instruction": "Klik Buka kecocokan untuk melihatnya di aplikasi web.",
    },
}


def normalize_language(language_code: str | None) -> str:
    return (language_code or "en").lower().replace("_", "-").split("-", 1)[0]


def _supported_language(language_code: str | None) -> str:
    language = normalize_language(language_code)
    return language if language in NOTIFICATION_MESSAGES else "en"


def _format_dates(date_from: date | None, date_to: date | None, language: str) -> str:
    messages = NOTIFICATION_MESSAGES[language]
    date_format = "%d.%m.%Y" if language == "ru" else "%Y-%m-%d"
    start = date_from.strftime(date_format) if date_from else messages["any_date"]
    if date_from == date_to:
        return start
    end = date_to.strftime(date_format) if date_to else messages["no_end_date"]
    return f"{start} – {end}"


def describe_request(
    language_code: str | None,
    *,
    departure: str,
    arrival: str,
    date_from: date | None,
    date_to: date | None,
) -> str:
    """Name a request by its route and dates, so that its card can be found."""
    dates = _format_dates(date_from, date_to, _supported_language(language_code))
    return f"{departure} → {arrival}, {dates}"


def _request_lines(
    language: str,
    *,
    departure: str,
    arrival: str,
    date_from: date | None,
    date_to: date | None,
    comment: str | None,
) -> list[str]:
    """Describe the other participant's request: route, dates and comment."""
    messages = NOTIFICATION_MESSAGES[language]
    dates = _format_dates(date_from, date_to, language)
    lines = [f"{departure} → {arrival}", messages["date"].format(dates=dates)]
    if comment:
        lines.append(messages["comment"].format(comment=comment))
    return lines


def get_candidate_notification(
    language_code: str | None,
    *,
    own_requests: list[str],
    candidate_name: str,
    departure: str,
    arrival: str,
    date_from: date | None,
    date_to: date | None,
    comment: str | None,
) -> tuple[str, str]:
    language = _supported_language(language_code)
    messages = NOTIFICATION_MESSAGES[language]
    lines = [
        messages["headline"],
        *own_requests,
        "",
        messages["candidate"].format(candidate_name=candidate_name),
        *_request_lines(
            language,
            departure=departure,
            arrival=arrival,
            date_from=date_from,
            date_to=date_to,
            comment=comment,
        ),
        "",
        messages["instruction"],
    ]
    return "\n".join(lines), messages["button"]


def get_match_notification(
    language_code: str | None,
    *,
    own_request: str,
    matched_name: str,
    departure: str,
    arrival: str,
    date_from: date | None,
    date_to: date | None,
    comment: str | None,
) -> tuple[str, str]:
    language = _supported_language(language_code)
    messages = NOTIFICATION_MESSAGES[language]
    lines = [
        messages["match_headline"],
        own_request,
        "",
        messages["matched_with"].format(matched_name=matched_name),
        *_request_lines(
            language,
            departure=departure,
            arrival=arrival,
            date_from=date_from,
            date_to=date_to,
            comment=comment,
        ),
        "",
        messages["match_instruction"],
    ]
    return "\n".join(lines), messages["button"]
