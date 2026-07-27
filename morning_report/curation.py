from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .collector import title_similarity
from .models import Article


SOURCE_KIND_WEIGHT = {
    "primary": 36,
    "association": 34,
    "vertical": 28,
    "aggregator": 12,
    "general": 6,
}


@dataclass(slots=True)
class EventCluster:
    event_id: str
    articles: list[Article]
    score: int

    @property
    def primary(self) -> Article:
        return self.articles[0]


def article_score(article: Article) -> int:
    priority_score = max(0, 52 - max(1, min(article.source_priority, 100)) * 2)
    kind_score = SOURCE_KIND_WEIGHT.get(article.source_kind, 4)
    evidence_score = (8 if article.summary.strip() else 0) + (3 if article.published_at.strip() else 0)
    taxonomy_score = min(len(article.tags), 5) * 4
    return priority_score + kind_score + evidence_score + taxonomy_score


def rank_articles(articles: list[Article]) -> list[Article]:
    return sorted(
        articles,
        key=lambda article: (-article_score(article), article.title.casefold(), article.url),
    )


def cluster_articles(articles: list[Article], profile: dict[str, Any]) -> list[EventCluster]:
    threshold = float(profile.get("event_similarity_threshold", 0.76))
    clusters: list[EventCluster] = []
    for article in rank_articles(articles):
        owner: EventCluster | None = None
        best_similarity = 0.0
        for cluster in clusters:
            similarity = title_similarity(article.title, cluster.primary.title)
            if similarity >= threshold and similarity > best_similarity:
                owner = cluster
                best_similarity = similarity
        if owner is None:
            clusters.append(EventCluster("", [article], article_score(article)))
        else:
            owner.articles.append(article)
            owner.score = max(owner.score, article_score(article)) + 2

    clusters.sort(key=lambda cluster: (-cluster.score, cluster.primary.title.casefold(), cluster.primary.url))
    for index, cluster in enumerate(clusters, 1):
        cluster.event_id = f"E{index:03d}"
        cluster.articles = rank_articles(cluster.articles)
    return clusters


def curate_articles(
    articles: list[Article],
    profile: dict[str, Any],
) -> tuple[list[Article], list[EventCluster]]:
    maximum_materials = int(profile.get("maximum_prompt_materials", 100))
    maximum_events = int(profile.get("maximum_prompt_events", maximum_materials))
    maximum_per_event = int(profile.get("maximum_sources_per_event", 3))

    selected: list[Article] = []
    selected_clusters: list[EventCluster] = []
    for cluster in cluster_articles(articles, profile)[:maximum_events]:
        room = maximum_materials - len(selected)
        if room <= 0:
            break
        members = cluster.articles[: min(maximum_per_event, room)]
        selected.extend(members)
        selected_clusters.append(EventCluster(cluster.event_id, members, cluster.score))
    return selected, selected_clusters
