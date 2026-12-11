import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from app.models import RunStats
from app.schemas import FundraisingItem, HiringItem, SpotlightItem, StoryItem, TalentMoveItem
from app.storage.db import DigestStore

SECTION_ORDER: tuple[tuple[str, str], ...] = (
    ("fundraising", "Fundraising"),
    ("talent_move", "Talent and Leadership Moves"),
    ("hiring", "Startups Hiring"),
    ("spotlight", "Company Spotlight"),
)


def _is_safe_url(url: str | None) -> bool:
    return bool(url) and url.startswith(("http://", "https://"))


def _format_utc(value: datetime | str) -> str:
    dt = datetime.fromisoformat(value) if isinstance(value, str) else value
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _headline_for(item: StoryItem) -> str:
    if isinstance(item, FundraisingItem):
        parts = [p for p in (item.round, item.amount) if p]
        return f"{item.company} ({', '.join(parts)})" if parts else item.company
    if isinstance(item, TalentMoveItem):
        return f"{item.person} — {item.new_role}"
    if isinstance(item, HiringItem):
        return f"{item.company} ({item.stage})" if item.stage else item.company
    return item.company


def _detail_lines(item: StoryItem) -> list[str]:
    if isinstance(item, FundraisingItem):
        lines = [f"- Summary: {item.summary}"]
        if item.round or item.amount:
            lines.append(f"- Round/Amount: {item.round or 'N/A'} | {item.amount or 'N/A'}")
        if item.investors:
            lines.append(f"- Investors: {', '.join(item.investors)}")
        return lines
    if isinstance(item, TalentMoveItem):
        lines = [f"- New role: {item.new_role}"]
        if item.previous_role:
            lines.append(f"- Previous role: {item.previous_role}")
        return lines + [f"- Summary: {item.summary}"]
    if isinstance(item, HiringItem):
        lines = [f"- Stage: {item.stage or 'N/A'}"]
        if item.notable_roles:
            lines.append(f"- Roles: {', '.join(item.notable_roles)}")
        if _is_safe_url(item.apply_or_source_url):
            lines.append(f"- Apply/Source: {item.apply_or_source_url}")
        return lines
    return [f"- What they do: {item.what_they_do}", f"- Why it matters: {item.why_it_matters}"]


def render_markdown(run: dict) -> str:
    """Render a saved run dictionary into deterministic Markdown."""
    stats: RunStats = run["stats"]
    mode, model = run.get("mode", "mock"), run.get("model", "mock")
    clusters_kept = max(0, stats.clusters - stats.clusters_prefiltered)
    tokens = stats.llm_input_tokens + stats.llm_output_tokens
    lines = [
        "# AI News Digest",
        f"Generated: {_format_utc(run['created_at'])} | Mode: {mode} ({model})",
    ]
    if mode == "mock":
        lines.append("> Mock data, not real extraction")
    lines.append(
        f"Stats: fetched={stats.items_fetched}, merged={stats.duplicates_merged}, "
        f"clusters_kept={clusters_kept}, published={stats.items_published}, "
        f"flagged={stats.items_flagged}, tokens={tokens}, est_cost=${stats.estimated_cost_usd:.4f}"
    )

    scores_map: dict[str, list[float]] = run.get("scores", {})
    for key, title in SECTION_ORDER:
        lines.extend(["", f"## {title}"])
        bucket: list[StoryItem] = run.get("items", {}).get(key, [])
        if not bucket:
            lines.append("No qualifying items this edition.")
            continue
        bucket_scores = scores_map.get(key, [])
        for idx, item in enumerate(bucket):
            score = bucket_scores[idx] if idx < len(bucket_scores) else 0.0
            lines.append(f"### {_headline_for(item)} (score: {score:.2f})")
            lines.extend(_detail_lines(item))
            if item.needs_review:
                lines.append(f"- Needs review: {', '.join(item.review_reasons) or 'flagged'}")
            safe_links = [f"[Source {i}]({u})" for i, u in enumerate(item.source_urls, 1) if _is_safe_url(u)]
            if safe_links:
                lines.append(f"- Sources: {' | '.join(safe_links)}")
    return "\n".join(lines) + "\n"


def render_json(run: dict) -> dict:
    """Render a saved run dictionary into a CMS-ready JSON payload."""
    stats: RunStats = run["stats"]
    created = run["created_at"]
    generated_at = created.astimezone(timezone.utc).isoformat() if isinstance(created, datetime) else str(created)
    scores_map: dict[str, list[float]] = run.get("scores", {})
    sections = []
    for key, title in SECTION_ORDER:
        bucket: list[StoryItem] = run.get("items", {}).get(key, [])
        bucket_scores = scores_map.get(key, [])
        items = [
            {**item.model_dump(mode="json"), "score": bucket_scores[i] if i < len(bucket_scores) else 0.0}
            for i, item in enumerate(bucket)
        ]
        sections.append({"key": key, "title": title, "items": items})
    return {
        "edition_id": run["run_id"],
        "generated_at": generated_at,
        "mode": run.get("mode", "mock"),
        "model": run.get("model", "mock"),
        "status": run.get("status", "completed"),
        "stats": stats.model_dump(mode="json"),
        "sections": sections,
    }


def write_edition_files(run: dict, out_dir: Path | str) -> tuple[Path, Path]:
    """Write edition.md and edition.json into out_dir."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    md_path, json_path = target / "edition.md", target / "edition.json"
    md_path.write_text(render_markdown(run), encoding="utf-8")
    json_path.write_text(json.dumps(render_json(run), indent=2), encoding="utf-8")
    return md_path, json_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Export latest edition from SQLite to Markdown and JSON.")
    parser.add_argument("--out", default="examples", help="Output directory for edition.md and edition.json.")
    args = parser.parse_args()
    run = DigestStore().get_latest_run()
    if run is None:
        print("No saved digest runs found in database.", file=sys.stderr)
        raise SystemExit(1)
    md_path, json_path = write_edition_files(run, args.out)
    print(f"Wrote {md_path} and {json_path} for edition {run['run_id']}")


if __name__ == "__main__":
    main()
