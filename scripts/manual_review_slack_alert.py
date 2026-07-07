#!/usr/bin/env python3
"""Query new certifid_riskdecisionservice.manual_review rows for the most recent
10-minute wall-clock window and post a summary to Slack.

Windows are aligned to fixed clock boundaries (:00, :10, :20, ...) rather than
"now minus 10 minutes", so consecutive runs tile without overlap or gaps as
long as the workflow fires at least once per window.
"""
import os
from datetime import datetime, timedelta, timezone

import duckdb
import requests

WINDOW_MINUTES = 10
DATABASE = "realtime_warehouse_production"
SCHEMA = "certifid_riskdecisionservice"
TABLE = "manual_review"
MAX_ROWS_LISTED = 20
DEFAULT_CHANNEL = "#test-hex-slack"


def window_bounds(now):
    floor_minute = (now.minute // WINDOW_MINUTES) * WINDOW_MINUTES
    window_end = now.replace(minute=floor_minute, second=0, microsecond=0)
    window_start = window_end - timedelta(minutes=WINDOW_MINUTES)
    return window_start, window_end


def fetch_new_reviews(window_start, window_end):
    token = os.environ["MOTHERDUCK_TOKEN"]
    con = duckdb.connect(f"md:?motherduck_token={token}")
    rows = con.execute(
        f"""
        SELECT identifier_type, identifier_value, reference_id, observed_at
        FROM {DATABASE}.{SCHEMA}.{TABLE}
        WHERE observed_at >= ? AND observed_at < ?
        ORDER BY observed_at
        """,
        [window_start, window_end],
    ).fetchall()
    return [
        {
            "identifier_type": r[0],
            "identifier_value": r[1],
            "reference_id": r[2],
            "observed_at": r[3].isoformat(),
        }
        for r in rows
    ]


def format_message(window_start, window_end, reviews):
    header = (
        f"*Manual review alert* — {len(reviews)} new item(s) between "
        f"{window_start.strftime('%Y-%m-%d %H:%M')} and {window_end.strftime('%H:%M')} UTC"
    )
    lines = [header]
    for r in reviews[:MAX_ROWS_LISTED]:
        lines.append(
            f"• `{r['identifier_type']}` = `{r['identifier_value']}` "
            f"(ref: `{r['reference_id']}`, observed: {r['observed_at']})"
        )
    remaining = len(reviews) - MAX_ROWS_LISTED
    if remaining > 0:
        lines.append(f"…and {remaining} more")
    return "\n".join(lines)


def post_to_slack(text):
    token = os.environ["SLACK_BOT_TOKEN"]
    channel = os.environ.get("SLACK_CHANNEL", DEFAULT_CHANNEL)
    resp = requests.post(
        "https://slack.com/api/chat.postMessage",
        headers={"Authorization": f"Bearer {token}"},
        json={"channel": channel, "text": text},
        timeout=15,
    )
    resp.raise_for_status()
    body = resp.json()
    if not body.get("ok"):
        raise RuntimeError(f"Slack API error: {body.get('error')}")


def main():
    now = datetime.now(timezone.utc)
    window_start, window_end = window_bounds(now)
    reviews = fetch_new_reviews(window_start, window_end)
    if not reviews:
        print(f"No new manual reviews in window {window_start} - {window_end}")
        return
    post_to_slack(format_message(window_start, window_end, reviews))
    print(f"Posted {len(reviews)} new manual review(s) to Slack")


if __name__ == "__main__":
    main()
