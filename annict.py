import requests

ANNICT_GRAPHQL_URL = "https://api.annict.com/graphql"

_QUERY = """
query SearchWorks($seasons: [String!]!, $after: String) {
  searchWorks(
    seasons: $seasons
    orderBy: { field: WATCHERS_COUNT, direction: DESC }
    first: 100
    after: $after
  ) {
    nodes {
      annictId
      title
      media
      seasonYear
      seasonName
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""


class AnnictClient:
    def __init__(self, token: str) -> None:
        self._headers = {"Authorization": f"Bearer {token}"}

    def get_tv_works(self, year: int, season: str) -> list[dict]:
        """
        指定クールのTVアニメ一覧を取得する。

        Args:
            year:   クール年 (例: 2025)
            season: "spring" / "summer" / "autumn" / "winter"

        Returns:
            Annictのwork辞書リスト (media == "TV" のみ)
        """
        season_str = f"{year}-{season}"
        works: list[dict] = []
        cursor: str | None = None

        while True:
            variables: dict = {"seasons": [season_str]}
            if cursor:
                variables["after"] = cursor

            resp = requests.post(
                ANNICT_GRAPHQL_URL,
                headers=self._headers,
                json={"query": _QUERY, "variables": variables},
                timeout=30,
            )
            resp.raise_for_status()
            body = resp.json()

            if "errors" in body:
                raise RuntimeError(f"Annict GraphQL error: {body['errors']}")

            page = body["data"]["searchWorks"]
            for w in page["nodes"]:
                if w.get("media") == "TV":
                    works.append(w)

            page_info = page["pageInfo"]
            if not page_info["hasNextPage"]:
                break
            cursor = page_info["endCursor"]

        return works
