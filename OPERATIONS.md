# Engineering review and release checks

## Findings from the January 2 audit

The 16:27 IST manual run [53287624584](https://github.com/nishanthselvakumar1302/StarBoy-bot-/actions/runs/53287624584) reached Telegram. The discovery, selection and publishing stages must be diagnosed separately.

| Desk | Raw | Eligible | Sent | Main exclusions after selection |
|---|---:|---:|---:|---|
| Cinema | 409 | 4 | 0 | Three model skips, one missing photo |
| Tamil Nadu | 253 | 17 | 1 | Fourteen missing photos, two unusable drafts |
| Sports | 62 | 0 | 0 | Ten known URLs, 49 off-topic, two low-signal leads, no eligible finalist |
| Tech and AI | 22 | 2 | 0 | Two missing photos |
| World | 80 | 2 | 0 | Two missing photos |

The 826 leads include repeated and unrelated items. A model 429 and publisher 403 responses were observed. The model rate limit does not explain all losses. Nineteen of the 25 eligible items failed photo checks. Expanding the pool, extracting higher-quality candidates and continuing through backups preserve editorial thresholds. Some publishers supply a text-only article. Some still refuse downloads. Honor restrictions and replace the article instead of bypassing a publisher.

## Architecture and trade-offs

1. GitHub cron and manual dispatch call schedule_guard.py, then run_batch.py. Delayed events consult current Indian time and the latest persisted slot. The earlier four-slot version was installed after the midday slot. GitHub cannot guarantee punctual execution. The former five-minute review workflow was invoking a disabled listener. It is now a manual help screen.
2. Each desk has a source list, subject policy, age window and scrape budget. transport.py uses per-thread connections, host limits, bounded streamed responses, redirect checks and one retry for connection errors and transient gateways. RSS feed failures and desk failures are isolated. Failed DNS may use a configured resolving proxy. Use a trusted, public-egress-only runner. Treat articles and redirects as untrusted. Keep secrets out of request headers to publishers.
3. Trends RSS is sampled for India, Tamil Nadu, US and UK. Regional coverage depends on the feed. International news also comes from world desks. Only dated topics within 12 hours qualify. Match the chosen story headline after clustering. Selected Tamil names are mapped to English. A single unrelated match in a secondary report must not transfer its trend to the primary article. Recent publisher coverage, exact search interest and relevance are separate signals. Syndication is possible. No Instagram trend API, social velocity measurement or proof of virality is implied. Search terms alone never supply an article date.
4. Cinema remains Tamil-first. At most one out-of-market film can be selected with recent domestic search and multi-publisher evidence or wider Tamil-market coverage. Only eligible project speculation with readable evidence can become BUZZ. Private gossip is excluded. Denials preserve publisher wording. The system does not manufacture breaking-news certainty.
5. The engine filters date, location, known URLs, similar titles, duplicates, graphic content and topic. Earlier broad matches such as “India” routed a government appointment to Sports. A video thumbnail could already contain a headline. Additional classification and URL checks cover those regressions. Content may still be misclassified. Check the source and publication date. Alerts require special attention to whether the restriction is still active.
6. Only publisher-associated photo candidates are used. Metadata, structured images, matched inline pictures, higher-resolution variants, and closely matching publisher alternatives are tried. Dimensions, detail, format and perceptual hashes filter bad images. No face identification, semantic image proof or automatic rights clearance. Preserve the original photo credit. Never reuse an image without a suitable licence.
7. Where enabled, Groq rewrites readable articles. Model rate limits retire that model for this batch. Source drafts are attributed. Sensitive updates use conservative copy. Heuristics check numbers, attribution markers and qualifications. They cannot verify a claim. AI-skipped cinema can surface for explicit review only under stricter rules. It is excluded from editor picks. Source titles can be long. Edit publisher wording into original copy before release.
8. The sender puts the photograph, draft caption, buttons and article link together. It retries connection establishment and limited 429 responses. A connection drop or read timeout marks the photo uncertain. The engine suppresses that URL for 48 hours, leaves a gap in card numbers and continues with another story. Three consecutive uncertain uploads stop the run. Reconcile uncertain numbers in the private chat before any manual resend. Each accepted draft updates local files atomically. The workflow places generated JPEGs and pending drafts outside the checkout so they cannot block the history rebase. GitHub pushes history at job end, including after ordinary engine failures. A killed runner, push failure or lost acknowledgement can still lose state. History covers 500 recent URLs, titles and photo hashes. Approval, publication and impression data are not inferred from that history.
9. MUSE is the sole callback reader. The inactive legacy reviewer is retained for compatibility tests. Do not run another poller, change the webhook or clear pending updates. Approve and Reject retain their existing payloads. Match chat ID, authorized sender and Telegram message ID in MUSE. Numbers restart in each batch. MUSE should validate, acknowledge via answerCallbackQuery promptly, and bind the caption and largest photo to that specific message. Acknowledge before slow processing. Persist decisions privately. Publish only on the owner's explicit instruction. Save the Instagram media ID and permalink privately. Reconcile unknown results against the account before retrying. This is the external integration contract, not code deployed to MUSE.
10. Live runs commit only history.json. It still contains public news URLs, titles, timing and image hashes. Old pending drafts, images and historical Git revisions have not been deleted. Old pending_batch.json on GitHub is not a current queue. If MUSE depends on GitHub-hosted images instead of Telegram, migrate that dependency to the Telegram photo before relying on v5. Keep preview artifacts and local data private when needed.

## Release checks

- Python 3.12, pinned direct dependencies, syntax and offline test suite. Fixtures cover the 31+1 ceiling, filters, buzz, phrase wrapping, feedback limits, malformed history, network retries, callback authorization in the legacy component, and partial sends.
- Read-only preview with live feeds. Inspect the per-desk log, batch_result JSON, review.json and actual images. Source availability and history vary between runs. Live Telegram, MUSE and AI results cannot be inferred from a preview.
- Check the private Telegram owner and bot configuration before operation. Approve one intended card, reject a second, confirm retrieval uses the exact photo and untruncated caption. Confirm the rejected card never reaches publication. No Instagram post was made as part of these checks.
- Observe the 07:00, 13:00, 17:00 and 19:00 slots, backup no-ops and history pushes. Check no overlapping publisher process is running. Monitor daily for one week. Investigate repeated zeros, a sudden drop in image acceptance or sustained HTTP failures by host. A quiet desk is preferable to filling it with unrelated news.

## Incident response

| Symptom | Check and action |
|---|---|
| No Actions event | Check enabled workflow, default branch and Actions availability. Backup checks share GitHub's scheduler. Manual all after checking delivery history is the fallback. |
| No news or a short batch | Read exclusions, network and photo counters. Try a preview before rerunning one affected desk. Do not erase history. |
| Telegram 400, 401 or 403 | Confirm chat ownership, bot token and that the owner started the chat. Never log the token or Telegram URL. |
| Telegram spinner or empty MUSE queue | Confirm MUSE owns callbacks. Do not restart GitHub polling. Check the correct bot and original message. Verify approval before calling Arise. |
| Publish outcome unknown | Inspect the Instagram profile and MUSE's receipt. Never blindly republish. |
| State push failed | Pause the schedule, compare actual Telegram messages with the last history checkpoint, reconcile locally and run a preview. |
| Rollback | Disable the workflow in Actions, revert the v5 code commit using a new commit, retain delivery history and review the old public-draft behaviour before restarting. |

References for operators include [GitHub schedule events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) and [Telegram callback queries](https://core.telegram.org/bots/api#callbackquery).
