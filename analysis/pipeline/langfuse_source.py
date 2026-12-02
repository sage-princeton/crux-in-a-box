"""Read full-fidelity observation pages from the trusted CRUX project."""

import json
from collections import Counter
from collections.abc import Iterator
from typing import Any

from dlt.sources.helpers.rest_client import RESTClient
from dlt.sources.helpers.rest_client.auth import HttpBasicAuth

from .records import PROJECT_ID, Record, identity


class LangfuseSource:
    """Fetch source pages through dlt's authenticated, retrying HTTP client."""

    def __init__(self, client: RESTClient, run_slug: str, window: tuple[str, str]) -> None:
        """Configure read-only access and a fixed run/time selection.

        :param client: Explicit authenticated HTTP dependency.
        :param run_slug: Original run slug; environment matching is lowercased.
        :param window: Inclusive start and exclusive end, in UTC ISO format.
        """
        self.run_slug, self.window = run_slug, window
        self.client = client

    @classmethod
    def from_secrets(cls, secrets: Record, run_slug: str, window: tuple[str, str]) -> "LangfuseSource":
        """Create the production client from the shared SSM secret bundle.

        :param secrets: Shared SSM settings, used only in memory.
        :param run_slug: Original CRUX run slug.
        :param window: Inclusive start and exclusive end in UTC ISO format.
        :returns: A source restricted to the configured CRUX endpoint.
        :raises ValueError: The configured endpoint is not the trusted US host.
        """
        if secrets["LANGFUSE_BASE_URL"].rstrip("/") != "https://us.cloud.langfuse.com":
            raise ValueError("Expected the trusted Langfuse US endpoint")
        client = RESTClient(
            base_url="https://us.cloud.langfuse.com/api/public/",
            auth=HttpBasicAuth(username=secrets["LANGFUSE_PUBLIC_KEY"], password=secrets["LANGFUSE_SECRET_KEY"]),
        )
        return cls(client, run_slug, window)

    def verify_project(self) -> None:
        """Reject credentials for any project other than CRUX.

        :raises ValueError: Keys identify an unexpected project.
        """
        response = self.client.get("projects", timeout=180)
        response.raise_for_status()
        projects = response.json()["data"]
        if [project["id"] for project in projects] != [PROJECT_ID]:
            raise ValueError("Langfuse keys do not identify the expected CRUX project")

    def scopes(self) -> list[Record]:
        """Return disjoint queries covering the run's environment or session.

        :returns: Environment query and session-only complement.
        """
        return [
            {"environment": self.run_slug.lower()},
            {
                "sessionId": self.run_slug,
                "filter": json.dumps(
                    [
                        {
                            "type": "stringOptions",
                            "column": "environment",
                            "operator": "none of",
                            "value": [self.run_slug.lower()],
                        }
                    ]
                ),
            },
        ]

    def pages(self, fields: str, metadata_keys: set[str], limit: int) -> Iterator[tuple[bytes, Record]]:
        """Yield every page, including empty pages with continuation cursors.

        :param fields: Explicit API field groups.
        :param metadata_keys: Every discovered metadata key, requested untruncated.
        :param limit: Maximum observations requested per page.
        :yields: Original HTTP response bytes and decoded page.
        :raises ValueError: Scope violation or nonadvancing pagination.
        """
        if any("," in key for key in metadata_keys):
            raise ValueError("A metadata key cannot be represented by expandMetadata")
        for scope in self.scopes():
            params = {
                **scope,
                "fields": fields,
                "limit": limit,
                "fromStartTime": self.window[0],
                "toStartTime": self.window[1],
            }
            if metadata_keys:
                params["expandMetadata"] = ",".join(sorted(metadata_keys))
            yield from self._scope_pages(params)

    def _scope_pages(self, params: Record) -> Iterator[tuple[bytes, Record]]:
        """Read one query to exhaustion and reject repeated cursors.

        :param params: Query parameters, copied by the caller for each scope.
        :yields: Complete source pages without altering source rows.
        :raises ValueError: Scope violation or nonadvancing pagination.
        """
        cursors: set[str] = set()
        while True:
            response = self.client.get("v2/observations", params=params, timeout=180)
            response.raise_for_status()
            page = response.json()
            for record in page["data"]:
                if record.get("projectId") != PROJECT_ID or not (
                    record.get("environment") == self.run_slug.lower() or record.get("sessionId") == self.run_slug
                ):
                    raise ValueError("Source returned an observation outside the selected run")
            yield response.content, page
            cursor = page.get("meta", {}).get("cursor")
            if not cursor:
                return
            if cursor in cursors:
                raise ValueError("Langfuse pagination did not advance")
            cursors.add(cursor)
            params["cursor"] = cursor

    def inventory(self) -> tuple[Counter[str], set[str]]:
        """Independently enumerate revision identities and all metadata keys.

        :returns: Source identity multiset and metadata expansion key set.
        """
        identities: Counter[str] = Counter()
        keys: set[str] = set()
        for _, page in self.pages("core,basic,time,metadata", set(), 1000):
            for record in page["data"]:
                identities[identity(record)] += 1
                keys.update(record.get("metadata") or {})
        return identities, keys

    def count(self) -> int:
        """Count matching observations using the independent Metrics API.

        :returns: Total across the same disjoint environment/session selections.
        """
        result = 0
        for scope in self.scopes():
            filters: list[dict[str, Any]] = json.loads(scope.get("filter", "[]"))
            field = "environment" if "environment" in scope else "sessionId"
            filters.append(
                {
                    "type": "stringOptions" if field == "environment" else "string",
                    "column": field,
                    "operator": "any of" if field == "environment" else "=",
                    "value": [scope[field]] if field == "environment" else scope[field],
                }
            )
            query = {
                "view": "observations",
                "metrics": [{"measure": "count", "aggregation": "count"}],
                "filters": filters,
                "fromTimestamp": self.window[0],
                "toTimestamp": self.window[1],
            }
            response = self.client.get("v2/metrics", params={"query": json.dumps(query)}, timeout=180)
            response.raise_for_status()
            result += sum(int(row["count_count"]) for row in response.json()["data"])
        return result
