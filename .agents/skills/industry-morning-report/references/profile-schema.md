# Profile schema

Profiles live in `profiles/*.json`. Copy `profiles/template.json` or use the bundled profile creator instead of editing the engine for a new industry.

## Required fields

- `id`: Lowercase letters, digits, and hyphens; maximum 63 characters.
- `display_name`: Human-readable industry name.
- `keywords`: Non-empty, narrow relevance terms.
- `sections`: Ordered, uniquely titled objects with `title` and `instructions`.
- `sources`: At least one public HTTP(S) RSS or web source without embedded credentials.

A web source also requires a CSS `selector`. Never place cookies, tokens, internal hostnames, credentials, or signed URLs in a profile.

## Quality controls

- `minimum_materials`: Refuse generation below this count.
- `minimum_events`: Refuse generation when materials collapse into too few independent events.
- `maximum_prompt_materials`: Bound prompt size and cost.
- `maximum_prompt_events`: Bound the number of independent events sent to the model.
- `maximum_sources_per_event`: Keep corroborating sources without flooding the prompt.
- `event_similarity_threshold`: Title-similarity threshold from `0.5` to `1`; test it against real snapshots.
- `minimum_citations`: Require supplied source URLs.
- `minimum_section_chars`: Reject nearly empty sections.
- `minimum_report_chars` and `maximum_report_chars`: Bound report length after whitespace removal.
- `used_url_retention_days`: Avoid recently published URLs.
- `snapshot_retention_days`: Remove old material snapshots after successful runs.

## Source objects

RSS source:

```json
{"type":"rss","name":"Example News","url":"https://example.com/feed.xml","max_items":30,"category":"industry","priority":5,"kind":"vertical"}
```

Web source:

```json
{"type":"web","name":"Example News","url":"https://example.com/news","selector":"article h2 a","max_items":30,"category":"industry","priority":5,"kind":"vertical"}
```

Lower `priority` values rank ahead of higher values. Recommended `kind` values are
`primary`, `association`, `vertical`, `aggregator`, and `general`. These values affect
selection order, not factual truth; reviewers must still open the cited page.

## Category rules

Each optional rule contains `category`, `keywords`, and optional `tags`. The first matching
rule assigns the category; every matching rule can still contribute tags. Verify category
distribution during a dry run; broad keywords can silently move most articles into one section.

## Tag rules

Use `tag_rules` for multi-dimensional industry knowledge that should not overwrite a single
article category:

```json
{"tag":"application:retail","keywords":["retail display","数字标牌","DOOH"]}
```

Keep proprietary or customer-specific rules in `profiles/*.local.json`. Those files are ignored
by Git. Never put customer names, internal domains, tokens, cookies, or signed URLs in a profile.
