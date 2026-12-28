from datetime import date

NOTIFICATION_MESSAGES = {
    "en": {
        "headline": "A new candidate matches your request(s) {request_numbers}!",
        "candidate": "Candidate: {candidate_name}",
        "date": "Date: {dates}",
        "comment": "Comment: {comment}",
        "instruction": "Click Open matches to view the candidate in the web app.",
        "button": "Open matches",
        "any_date": "any date",
        "no_end_date": "no end date",
        "match_headline": "A new match was found for your request #{request_number}!",
        "matched_with": "Matched with: {matched_name}",
        "match_instruction": "Click Open matches to view it in the web app.",
    },
    "ru": {
        "headline": ("Новый кандидат подходит для ваших запросов " "{request_numbers}!"),
        "candidate": "Кандидат: {candidate_name}",
        "date": "Дата: {dates}",
        "comment": "Комментарий: {comment}",
        "instruction": ("Нажмите «Открыть совпадения», чтобы увидеть " "кандидата в приложении."),
        "button": "Открыть совпадения",
        "any_date": "любая дата",
        "no_end_date": "без даты окончания",
        "match_headline": "Найдено новое совпадение для вашего запроса #{request_number}!",
        "matched_with": "Совпадение с: {matched_name}",
        "match_instruction": ("Нажмите «Открыть совпадения», чтобы увидеть " "его в приложении."),
    },
    "id": {
        "headline": "Kandidat baru cocok dengan permintaan Anda {request_numbers}!",
        "candidate": "Kandidat: {candidate_name}",
        "date": "Tanggal: {dates}",
        "comment": "Komentar: {comment}",
        "instruction": "Klik Buka kecocokan untuk melihat kandidat di aplikasi web.",
        "button": "Buka kecocokan",
        "any_date": "tanggal apa pun",
        "no_end_date": "tanpa tanggal akhir",
        "match_headline": "Kecocokan baru ditemukan untuk permintaan Anda #{request_number}!",
        "matched_with": "Cocok dengan: {matched_name}",
        "match_instruction": "Klik Buka kecocokan untuk melihatnya di aplikasi web.",
    },
}


def normalize_language(language_code: str | None) -> str:
    return (language_code or "en").lower().replace("_", "-").split("-", 1)[0]


def _format_date(value: date | None, language: str, fallback: str) -> str:
    if value is None:
        return fallback
    if language == "ru":
        return value.strftime("%d.%m.%Y")
    return value.isoformat()


def _supported_language(language_code: str | None) -> str:
    language = normalize_language(language_code)
    return language if language in NOTIFICATION_MESSAGES else "en"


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
    if date_from == date_to:
        dates = _format_date(date_from or date_to, language, messages["any_date"])
    else:
        start = _format_date(date_from, language, messages["any_date"])
        end = _format_date(date_to, language, messages["no_end_date"])
        dates = f"{start} – {end}"

    lines = [f"{departure} → {arrival}", messages["date"].format(dates=dates)]
    if comment:
        lines.append(messages["comment"].format(comment=comment))
    return lines


def get_candidate_notification(
    language_code: str | None,
    *,
    request_numbers: str,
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
        messages["headline"].format(request_numbers=request_numbers),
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
    request_number: int,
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
        messages["match_headline"].format(request_number=request_number),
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
