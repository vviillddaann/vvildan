"""Queries to Wikidata, shared by the Wikidata scripts. Not run by itself."""

import json
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SPARQL_URL = "https://query.wikidata.org/sparql"
API_URL = "https://www.wikidata.org/w/api.php"
USER_AGENT = "vvildan-location-localizer/1.0 (location localization importer)"
MAX_ATTEMPTS = 6
REQUEST_DELAY_SECONDS = 0.5
SPARQL_BATCH_SIZE = 100
ENTITY_BATCH_SIZE = 50


def batches(values: list[str], size: int):
    for start in range(0, len(values), size):
        yield values[start : start + size]


def fetch_json(url: str, params: dict[str, str]) -> dict:
    request_url = f"{url}?{urlencode(params)}"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        request = Request(
            request_url,
            headers={
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urlopen(request, timeout=120) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504}:
                raise
            caught_error = error
            retry_after = error.headers.get("Retry-After")
            delay = float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
        except (URLError, TimeoutError, ConnectionError) as error:
            caught_error = error
            delay = 2**attempt

        if attempt == MAX_ATTEMPTS:
            raise RuntimeError(
                f"Request failed after {MAX_ATTEMPTS} attempts: {url}"
            ) from caught_error
        delay = min(60.0, delay)
        print(f"Request failed; retrying in {delay:.1f}s", file=sys.stderr)
        time.sleep(delay)

    raise AssertionError("unreachable")


def sparql_entities(property_id: str, codes: set[str]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    ordered_codes = sorted(codes)
    total_batches = (len(ordered_codes) + SPARQL_BATCH_SIZE - 1) // SPARQL_BATCH_SIZE
    for batch_number, code_batch in enumerate(batches(ordered_codes, SPARQL_BATCH_SIZE), start=1):
        values = " ".join(json.dumps(code) for code in code_batch)
        query = f"""
            SELECT DISTINCT ?item ?code WHERE {{
              VALUES ?code {{ {values} }}
              ?item wdt:{property_id} ?code.
            }}
        """
        payload = fetch_json(SPARQL_URL, {"query": query, "format": "json"})
        for binding in payload["results"]["bindings"]:
            code = binding["code"]["value"].strip().upper()
            qid = binding["item"]["value"].rsplit("/", 1)[-1]
            result.setdefault(code, set()).add(qid)
        print(
            f"Wikidata {property_id}: batch {batch_number}/{total_batches}",
            file=sys.stderr,
        )
        time.sleep(REQUEST_DELAY_SECONDS)
    return result


def entity_labels(qids: set[str], languages: set[str]) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    ordered_qids = sorted(qids, key=lambda value: int(value[1:]))
    total_batches = (len(ordered_qids) + ENTITY_BATCH_SIZE - 1) // ENTITY_BATCH_SIZE
    for batch_number, qid_batch in enumerate(batches(ordered_qids, ENTITY_BATCH_SIZE), start=1):
        payload = fetch_json(
            API_URL,
            {
                "action": "wbgetentities",
                "ids": "|".join(qid_batch),
                "props": "labels",
                "languages": "|".join(sorted(languages)),
                "format": "json",
                "formatversion": "2",
            },
        )
        for qid, entity in payload.get("entities", {}).items():
            if entity.get("missing"):
                continue
            labels = {
                language.lower().split("-", 1)[0]: value["value"].strip()
                for language, value in entity.get("labels", {}).items()
                if value.get("value", "").strip()
            }
            result[qid] = labels
        print(
            f"Wikidata labels: batch {batch_number}/{total_batches}",
            file=sys.stderr,
        )
        time.sleep(REQUEST_DELAY_SECONDS)
    return result
