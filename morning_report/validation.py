from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from .models import Article
from .curation import cluster_articles


URL_PATTERN = re.compile(r"https?://[^\s)>\]】]+")
HEADING_PATTERN = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


@dataclass(slots=True)
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    used_urls: set[str] = field(default_factory=set)

    @property
    def valid(self) -> bool:
        return not self.errors


def _split_sections(report: str) -> dict[str, str]:
    matches = list(HEADING_PATTERN.finditer(report))
    result: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(report)
        result[match.group(1).strip()] = report[match.end():end]
    return result


def _normalized_heading(value: str) -> str:
    value = re.sub(r"^[\s#>*\-一二三四五六七八九十\d.、:：()（）]+", "", value)
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", value).casefold()


def repair_report_format(report: str, profile: dict[str, Any]) -> str:
    """Repair low-risk formatting drift without altering factual content."""
    expected = [str(section["title"]) for section in profile["sections"]]

    def replace_heading(match: re.Match[str]) -> str:
        actual = match.group(1).strip()
        if actual in expected:
            return f"## {actual}"
        normalized = _normalized_heading(actual)
        candidates = [
            title
            for title in expected
            if normalized
            and (
                normalized in _normalized_heading(title)
                or _normalized_heading(title) in normalized
                or difflib.SequenceMatcher(None, normalized, _normalized_heading(title)).ratio() >= 0.84
            )
        ]
        return f"## {candidates[0]}" if len(candidates) == 1 else match.group(0)

    repaired = HEADING_PATTERN.sub(replace_heading, report.strip())
    lines = repaired.splitlines()
    for index, line in enumerate(lines):
        plain = re.sub(r"[*_#>\s]", "", line)
        if plain.startswith(("今日核心信号：", "今日核心信号:", "核心信号：", "核心信号:")):
            signal = re.sub(r"^(今日)?核心信号[：:]", "", plain, count=1).strip()
            lines[index] = f"📌 {signal}"
    return "\n".join(lines).strip()


def readable_char_count(report: str) -> int:
    without_targets = re.sub(r"\]\(https?://[^)]+\)", "]", report)
    without_urls = URL_PATTERN.sub("", without_targets)
    without_markup = re.sub(r"[#>*_`\-\[\]()]", "", without_urls)
    return len(re.sub(r"\s+", "", without_markup))


def validate_report(report: str, articles: list[Article], profile: dict[str, Any]) -> ValidationResult:
    result = ValidationResult()
    allowed_urls = {article.url for article in articles}
    report_urls = {url.rstrip(".,，。") for url in URL_PATTERN.findall(report)}
    result.used_urls = report_urls & allowed_urls

    invented = sorted(report_urls - allowed_urls)
    if invented:
        result.errors.append(f"Report contains {len(invented)} URL(s) not present in the supplied materials")

    sections = _split_sections(report)
    expected_titles = [section["title"] for section in profile["sections"]]
    for title in expected_titles:
        if title not in sections:
            result.errors.append(f"Missing required section: {title}")
        elif len(re.sub(r"\s+", "", sections[title])) < int(profile.get("minimum_section_chars", 40)):
            result.errors.append(f"Section is too short: {title}")

    url_owner: dict[str, str] = {}
    event_by_url: dict[str, str] = {}
    for cluster in cluster_articles(articles, profile):
        for article in cluster.articles:
            event_by_url[article.url] = cluster.event_id
    event_owner: dict[str, str] = {}
    for title, body in sections.items():
        for url in set(URL_PATTERN.findall(body)):
            url = url.rstrip(".,，。")
            if url in url_owner and url_owner[url] != title:
                result.errors.append(f"The same source URL is reused across sections: {url}")
            url_owner[url] = title
            event_id = event_by_url.get(url)
            if event_id and event_id in event_owner and event_owner[event_id] != title:
                result.errors.append(f"The same event is reused across sections: {event_id}")
            elif event_id:
                event_owner[event_id] = title

    char_count = readable_char_count(report)
    minimum = int(profile.get("minimum_report_chars", 500))
    maximum = int(profile.get("maximum_report_chars", 2500))
    if char_count < minimum or char_count > maximum:
        result.errors.append(f"Readable report length {char_count} is outside the allowed range {minimum}-{maximum}")

    if len(result.used_urls) < int(profile.get("minimum_citations", 3)):
        result.errors.append("Report does not cite enough supplied source URLs")

    if not re.search(r"(?m)^📌", report):
        result.errors.append("Missing final key-signal line beginning with 📌")
    return result
