import unittest

from morning_report.curation import cluster_articles, curate_articles, rank_articles
from morning_report.models import Article


class CurationTests(unittest.TestCase):
    def test_vertical_source_ranks_above_general_source(self):
        general = Article(
            title="General display update",
            url="https://general.example/a",
            source="General",
            source_priority=20,
            source_kind="general",
        )
        vertical = Article(
            title="Specialist LED update",
            url="https://vertical.example/a",
            source="Vertical",
            source_priority=2,
            source_kind="vertical",
        )
        self.assertIs(rank_articles([general, vertical])[0], vertical)

    def test_similar_titles_form_one_event_but_keep_both_sources(self):
        articles = [
            Article(
                title="Company launches a new MicroLED display",
                url="https://one.example/a",
                source="One",
                source_priority=2,
                source_kind="vertical",
            ),
            Article(
                title="Company launches new MicroLED display",
                url="https://two.example/b",
                source="Two",
                source_priority=3,
                source_kind="vertical",
            ),
            Article(
                title="A separate supply chain investment",
                url="https://three.example/c",
                source="Three",
            ),
        ]
        clusters = cluster_articles(articles, {"event_similarity_threshold": 0.8})
        self.assertEqual(len(clusters), 2)
        self.assertEqual(len(clusters[0].articles), 2)

    def test_curation_limits_sources_per_event_without_losing_event(self):
        articles = [
            Article(
                title=f"Company launches new MicroLED display {suffix}",
                url=f"https://example.com/{suffix}",
                source=suffix,
                source_priority=index,
                source_kind="vertical",
            )
            for index, suffix in enumerate(("A", "B", "C"), 1)
        ]
        selected, clusters = curate_articles(
            articles,
            {
                "event_similarity_threshold": 0.75,
                "maximum_prompt_materials": 10,
                "maximum_prompt_events": 5,
                "maximum_sources_per_event": 2,
            },
        )
        self.assertEqual(len(clusters), 1)
        self.assertEqual(len(selected), 2)


if __name__ == "__main__":
    unittest.main()
