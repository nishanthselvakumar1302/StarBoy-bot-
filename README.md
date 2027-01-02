# STAR BOY v5

Tamil-first editorial desk for @starboy.in. Each batch creates private Telegram review drafts. **A draft is never permission to publish.** The editor checks the article, photo and caption, taps Approve on that message, and explicitly requests publishing in MUSE. This repository has no Instagram publisher.

[Engineering review and live checklist](OPERATIONS.md) · [Configuration](editorial.toml) · [Workflow](.github/workflows/starboy.yml)

## Deploy on GitHub

1. Use the default branch main. The Actions tab should list STAR BOY v5. Keep the schedule on one repository only. Avoid running a second copy with the production bot. Pause the workflow in Actions during first-time configuration if needed.
2. Start a private chat with your Telegram bot. In GitHub Settings → Secrets and variables → Actions, set repository secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to the bot token and your positive private chat ID. Keep existing working values. Never paste them in a commit, ticket or screenshot. Restrict repository write and workflow dispatch access.
3. Optionally set `GROQ_API_KEY` for rewriting and `TAVILY_API_KEY` for supplementary cinema search. Both are optional. Omit keys for publisher-only mode. Check provider quotas and billing on your account. Telegram credentials are unnecessary for previews.
4. Permit Actions to write repository contents for history.json. If branch rules block the bot, use a dedicated private deployment repository where the workflow can save state. Never bypass branch protection. Do not run simultaneous deployments.
5. Open Actions → STAR BOY v5 → Run workflow. Select main and check **Preview only** to skip Telegram delivery (manual runs default to live review). Start with MORNING, then all. Download the preview artifact and inspect review.json and JPEGs. Artifacts can be visible to repository readers. Use local previews for confidential work. Preview disables Telegram, Groq, Tavily and history writes. Public source requests still run. Preview uses the existing history, and MORNING forces one example.
6. For the first live check, select one desk and leave Preview only unchecked. A live desk can send its full quota. Check the private chat, photo, title, source and handle. Check that history.json was pushed. Reject a disposable card. For a real post, verify the selected photo is usable and the report still current. Tap Approve once. Request a preview of the approved message in MUSE before authorizing any live publication. Use Arise only when ready to publish. Confirm the returned Instagram permalink and that one post exists.
7. Verify the next scheduled job in Actions. Check the event is schedule, the slot key is correct and a backup exits early after a successful delivery. Check the first morning separately. Never run a live batch solely to test a new code change.

## Daily operation

| IST | Max news | Additional card | Recovery checks |
|---|---:|---|---|
| 07:00 | 31 | One original motivation card | 07:15, 07:45 |
| 13:00 | 31 | None | 13:15, 13:45 |
| 17:00 | 31 | None | 17:15, 17:45 |
| 19:00 | 31 | None | 19:15, 19:45 |

The limits are 10 cinema, 6 Tamil Nadu, 5 sport, 5 tech and AI, 5 India/world. These are research capacity limits. Publish selectively. An empty search cannot justify recycling an old card. Manual runs bypass the schedule lock but respect story history and the daily morning flag. Manual all during the morning window can include motivation.

The workflow checks current IST after a serialized checkout of main. The latest slot remains open for 105 minutes. Delivery of one news card closes it to scheduled replays. A morning-only result leaves the news slot open. Failed or uncertain Telegram sends close the slot for manual reconciliation. A completely empty search can retry at the next check. The bot sends at most one empty notice per slot when it can save history. Delayed events are matched to the current open slot. All three triggers depend on GitHub and are best effort.

## Local verification with Python 3.12

Run from a disposable checkout. These PowerShell commands keep the engine in preview mode.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -q test_starboy_v4 test_telegram_review test_v5
$env:STARBOY_DRY_RUN="1"
$env:STARBOY_ENGINE="all"
.\.venv\Scripts\python.exe run_batch.py
.\.venv\Scripts\python.exe preview_audit.py
```

On Linux, use `python3.12 -m venv .venv` and `.venv/bin/python`. Run `STARBOY_DRY_RUN=1 STARBOY_ENGINE=all .venv/bin/python run_batch.py`, then `.venv/bin/python preview_audit.py`. A failed test or empty preview warrants inspection. Some tests deliberately simulate delivery errors. Check the final unittest result. Review only the manifest from a successful run. Old local JPEGs may still be in the directory.

## Configuration and audience feedback

- Edit editorial.toml for approved feeds, search regions, Tamil spelling aliases and handle. Keep the schedule guard, UTC cron and morning window aligned. Desk modules contain category filters, age, scrape budget and quota.
- A repository variable `STARBOY_MEME_IDEAS=1` adds up to two private Tanglish writing prompts in the recap for matching topics. Default off. The editor creates memes and reels separately. No automatic posting.
- For learning, keep a local file outside the repository. Use a comparable observation window, for example 48 hours after each Instagram post. Use the exact uppercase card tag, e.g. TAMIL CINEMA, SPORTS or TECH & AI. Give each published post a unique ID. Supply only nonnegative counts for actual observed metrics. Leave unavailable posts out. Do not infer follows from total account growth.
- Required CSV header is `post_id,published,tag,reach,shares,saves,follows`. Example synthetic row is `sample-1,true,SPORTS,1600,34,15,4`.
- Run `python insights_import.py /path/to/private.csv`. Paste the resulting anonymous JSON into the GitHub Actions secret `STARBOY_INSIGHTS`. Replace it weekly. No data means neutral ranking. A direct Instagram Insights connection is not configured.
- Only published rows with at least 100 reach count. Duplicate IDs are ignored. With six qualifying posts overall and three per tag, compare the tag's average (shares + saves + 2 × follows) / reach with the overall mean. Cap individual rates at 30%, shrink small samples towards neutral and limit influence to four points. BUZZ is excluded from bonuses. This adjustment cannot make an ineligible story eligible.

## Editorial routine

Choose a mix of timely local utility and fan conversation. Check Chennai closures against the operator, political claims against the original statement, and film announcements against the production team. Attribute claims. Keep uncertainty in the image and caption. Reject unlicensed images, unrelated stock photos, stale dates, misleading crops and copied watermarks. Check corrections before publication. Never turn tragedy or allegations into humour.

Track shares and saves per 1,000 reached, follows per 1,000 reached, corrections and qualified collaboration enquiries. Compare a short factual headline with an audience-specific question on comparable posts. Change one thing at a time. Keep a dated portfolio of examples and actual results for potential partners. Label paid work and keep it separate from news selection.
