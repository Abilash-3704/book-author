"""
Wikipedia retrieval via the public MediaWiki REST API.

Two requests per lookup:
1. MediaWiki search API  → find the best matching article title
2. Wikimedia REST summary API → get the plain-text extract (no wikitext)

No API key required. User-Agent is required by Wikimedia policy.
"""
import requests

_SEARCH_URL = "https://en.wikipedia.org/w/api.php"
_SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary"
_HEADERS = {"User-Agent": "BookAuthorBot/1.0 (educational; contact@example.com)"}
_TIMEOUT = 10

_EMPTY = {"found": False, "title": "", "content": "", "url": ""}


def search_wikipedia(query: str) -> dict:
    """Return the best Wikipedia article for a query.

    Returns:
        {
            "found": bool,
            "title": str,
            "content": str,   # plain-text extract, several paragraphs
            "url": str,
        }
    """
    try:
        search_resp = requests.get(
            _SEARCH_URL,
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": 1,
                "format": "json",
            },
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        search_resp.raise_for_status()
        results = search_resp.json().get("query", {}).get("search", [])
        if not results:
            return _EMPTY

        title = results[0]["title"]

        summary_resp = requests.get(
            f"{_SUMMARY_URL}/{requests.utils.quote(title)}",
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        summary_resp.raise_for_status()

        data = summary_resp.json()
        return {
            "found": True,
            "title": title,
            "content": data.get("extract", ""),
            "url": data.get("content_urls", {}).get("desktop", {}).get("page", ""),
        }

    except requests.RequestException as exc:
        print(f"[wikipedia] request failed for {query!r}: {exc}")
        return _EMPTY
