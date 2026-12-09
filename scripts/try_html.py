from app.connectors.html import HTMLConnector

c = HTMLConnector(
    "YC Blog",
    "https://www.ycombinator.com/blog",
    max_articles=3,
    link_filter="/blog/",
    exclude=("/blog/author/", "/blog/tag/", "/blog/content/", "/blog/jobs", "/blog/startup-school"),
)
items = c.fetch()
print(len(items), "items")
for i in items:
    print("-", i.title, "|", i.published_at, "|", len(i.clean_text), "chars")
    print("  ", i.url)
    print("  ", i.clean_text[:300].replace("\n", " "))