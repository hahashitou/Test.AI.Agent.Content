import logging
import posixpath
import re
from typing import Any

import httpx
import yaml
from bs4 import BeautifulSoup

from .models import (
    CatalogSource,
    InlineMarkdownMetadata,
    LearningObjectDto,
    LearningObjectType,
)
from .settings import Settings

logger = logging.getLogger(__name__)

INCLUDE_PATTERN = re.compile(
    r"\[!include\s*\[[^\]]*\]\s*\((?P<path>[^)]+)\)\]",
    re.IGNORECASE,
)
FRONTMATTER_PATTERN = re.compile(r"^---\s*\r?\n.*?\r?\n---\s*\r?\n", re.DOTALL)
NO_LOC_PATTERN = re.compile(
    r':::no-loc text="([^"]*(?:\\.[^"]*)*)":::',
    re.IGNORECASE,
)
KNOWLEDGE_CHECK_PATTERN = re.compile(
    r"^#{1,6}\s*.*?knowledge\s+check.*?$(?:\r?\n.*?)*?"
    r"(?=\r?\n#{1,6}\s|\Z)",
    re.IGNORECASE | re.MULTILINE,
)
ROOT_LINK_PATTERN = re.compile(r"\[([^\]]*)\]\((/[^)]+)\)")
GITHUB_URL_PATTERN = re.compile(
    r"https://github\.com/(?P<org>[^/]+)/(?P<repo>[^/]+)/(?:blob|tree)/"
    r"(?P<branch>[^/]+)/",
    re.IGNORECASE,
)


class MicrosoftLearnProcessor:
    def __init__(self, settings: Settings, catalog_service: Any) -> None:
        self._settings = settings
        self._catalog_service = catalog_service
        headers = {"Accept": "application/vnd.github+json"}
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"
        self._client = httpx.AsyncClient(timeout=30, headers=headers)

    async def close(self) -> None:
        await self._client.aclose()

    async def process(self, uid: str, catalog_id: str) -> list[LearningObjectDto]:
        item = await self._get_catalog_object(uid)
        if not item:
            return []
        item_type = str(item.get("type", "")).lower()
        if item_type == "unit":
            return await self._process_unit(item)
        if item_type == "module":
            return await self._process_module(item, catalog_id)
        if item_type in {"learningpath", "learning_path"}:
            return await self._process_learning_path(item, catalog_id)
        return []

    async def _get_catalog_object(self, uid: str) -> dict[str, Any] | None:
        response = await self._client.get(
            self._settings.ms_learn_catalog_url,
            params={"type": "modules,learningPaths,units", "uid": uid},
        )
        response.raise_for_status()
        payload = response.json()
        for key in ("units", "modules", "learningPaths"):
            values = payload.get(key) or []
            if values:
                return values[0]
        return None

    async def _all_modules(self) -> list[dict[str, Any]]:
        response = await self._client.get(
            self._settings.ms_learn_catalog_url,
            params={"type": "modules"},
        )
        response.raise_for_status()
        return response.json().get("modules") or []

    async def _process_unit(
        self,
        unit: dict[str, Any],
    ) -> list[LearningObjectDto]:
        uid = unit["uid"]
        module = next(
            (
                candidate
                for candidate in await self._all_modules()
                if uid in (candidate.get("units") or [])
            ),
            None,
        )
        if not module:
            return []
        catalog_item = await self._catalog_service.get_by_source_id(module["uid"])
        module_catalog_id = catalog_item.id if catalog_item else module["uid"]
        results = await self._process_module(module, module_catalog_id)
        return [result for result in results if result.source_id == uid]

    async def _process_module(
        self,
        module: dict[str, Any],
        module_catalog_id: str,
    ) -> list[LearningObjectDto]:
        details = await self._get_github_details(module["url"])
        contents = await self._github_json(
            f"/repos/{details['organization']}/{details['repository']}"
            f"/contents/{details['path']}",
            params={"ref": details["branch"]},
        )
        files = [item for item in contents if item.get("type") == "file"]
        module_file = next(
            item for item in files if item["name"].lower().startswith("index.")
        )
        module_yaml = await self._download_yaml(module_file["download_url"])
        unit_files = [
            item
            for item in files
            if item["name"].lower().endswith(".yml")
            and not item["name"].lower().startswith("index.")
        ]
        units = [await self._download_yaml(item["download_url"]) for item in unit_files]

        results = [
            LearningObjectDto(
                id=module_catalog_id,
                name=module_yaml.get("title") or module.get("title") or module["uid"],
                description=module_yaml.get("summary") or module.get("summary"),
                position="0",
                type=LearningObjectType.LEVEL_TWO,
                catalog_id=module_catalog_id,
                source=CatalogSource.MICROSOFT_LEARN,
                source_id=module["uid"],
            )
        ]
        unit_order = module_yaml.get("units") or module.get("units") or []
        for unit in units:
            if self._is_knowledge_check(unit):
                continue
            try:
                content = await self._load_unit_markdown(unit, details)
                content = await self._process_markdown(
                    content,
                    details,
                    details["path"],
                )
                if not content.strip():
                    continue
                uid = unit["uid"]
                position = unit_order.index(uid) if uid in unit_order else 0
                results.append(
                    LearningObjectDto(
                        id=uid,
                        name=unit.get("title") or uid,
                        position=str(position),
                        type=LearningObjectType.INLINE_MARKDOWN,
                        catalog_id=uid,
                        ancestor_catalog_ids=[module_catalog_id],
                        inline_markdown=InlineMarkdownMetadata(content=content),
                        source=CatalogSource.MICROSOFT_LEARN,
                        source_id=uid,
                    )
                )
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                logger.error("Failed to process Microsoft Learn unit: %s", exc)
        return results

    async def _process_learning_path(
        self,
        learning_path: dict[str, Any],
        learning_path_catalog_id: str,
    ) -> list[LearningObjectDto]:
        results = [
            LearningObjectDto(
                id=learning_path_catalog_id,
                name=learning_path.get("title") or learning_path["uid"],
                description=learning_path.get("summary"),
                position="0",
                type=LearningObjectType.LEVEL_THREE,
                catalog_id=learning_path_catalog_id,
                source=CatalogSource.MICROSOFT_LEARN,
                source_id=learning_path["uid"],
            )
        ]
        for index, module_uid in enumerate(learning_path.get("modules") or []):
            module = await self._get_catalog_object(module_uid)
            if not module:
                continue
            catalog_item = await self._catalog_service.get_by_source_id(module_uid)
            module_catalog_id = catalog_item.id if catalog_item else module_uid
            module_results = await self._process_module(module, module_catalog_id)
            for item in module_results:
                if item.type == LearningObjectType.LEVEL_TWO:
                    item.position = str(index)
                    item.ancestor_catalog_ids = [learning_path_catalog_id]
                else:
                    item.ancestor_catalog_ids = [
                        learning_path_catalog_id,
                        module_catalog_id,
                    ]
            results.extend(module_results)
        return results

    async def _get_github_details(self, url: str) -> dict[str, Any]:
        response = await self._client.get(url)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")

        def meta(name: str) -> str | None:
            tag = soup.select_one(f"meta[name='{name}']")
            return tag.get("content") if tag else None

        source_path = meta("source_path")
        git_url = meta("gitcommit") or meta("original_content_git_url")
        if not source_path or not git_url:
            raise ValueError(f"Missing source metadata in Microsoft Learn page: {url}")
        source_path = re.sub(r"/index\.yml$", "", source_path, flags=re.IGNORECASE)
        match = GITHUB_URL_PATTERN.search(git_url)
        return {
            "organization": match.group("org") if match else "MicrosoftDocs",
            "repository": match.group("repo") if match else "learn",
            "branch": match.group("branch") if match else "main",
            "path": source_path,
        }

    async def _github_json(
        self,
        path: str,
        *,
        params: dict[str, str] | None = None,
    ) -> Any:
        response = await self._client.get(
            self._settings.github_api_url.rstrip("/") + path,
            params=params,
        )
        response.raise_for_status()
        return response.json()

    async def _download_yaml(self, url: str) -> dict[str, Any]:
        response = await self._client.get(url)
        response.raise_for_status()
        value = yaml.safe_load(response.text)
        if not isinstance(value, dict):
            raise ValueError(f"Expected a YAML object from {url}")
        return value

    async def _raw_content(
        self,
        details: dict[str, Any],
        path: str,
    ) -> str:
        url = (
            f"https://raw.githubusercontent.com/{details['organization']}/"
            f"{details['repository']}/{details['branch']}/{path.lstrip('/')}"
        )
        response = await self._client.get(url)
        response.raise_for_status()
        return response.text

    async def _load_unit_markdown(
        self,
        unit: dict[str, Any],
        details: dict[str, Any],
    ) -> str:
        content = unit.get("content") or ""
        paths = [match.group("path") for match in INCLUDE_PATTERN.finditer(content)]
        if not paths:
            return ""
        values = [
            await self._raw_content(
                details,
                posixpath.normpath(posixpath.join(details["path"], path)),
            )
            for path in paths
        ]
        return "\n\n".join(values)

    async def _process_markdown(
        self,
        content: str,
        details: dict[str, Any],
        markdown_path: str,
        visited: set[str] | None = None,
    ) -> str:
        content = FRONTMATTER_PATTERN.sub("", content, count=1)
        visited = visited or set()
        for match in list(INCLUDE_PATTERN.finditer(content))[::-1]:
            include_path = posixpath.normpath(
                posixpath.join(posixpath.dirname(markdown_path), match.group("path"))
            )
            if include_path in visited:
                continue
            visited.add(include_path)
            included = await self._raw_content(details, include_path)
            included = await self._process_markdown(
                included,
                details,
                include_path,
                visited,
            )
            content = content[: match.start()] + included + content[match.end() :]
            visited.remove(include_path)
        content = NO_LOC_PATTERN.sub(lambda match: match.group(1).replace('\\"', '"'), content)
        content = KNOWLEDGE_CHECK_PATTERN.sub("", content)
        content = ROOT_LINK_PATTERN.sub(
            lambda match: (
                f"[{match.group(1)}]"
                f"(https://learn.microsoft.com/en-us/{match.group(2).lstrip('/')})"
            ),
            content,
        )
        return content.strip()

    @staticmethod
    def _is_knowledge_check(unit: dict[str, Any]) -> bool:
        quiz = unit.get("quiz")
        content = str(unit.get("content") or "").strip()
        title = str(unit.get("title") or "").strip().lower()
        return bool(quiz and (not content or title == "module assessment"))

