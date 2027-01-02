"""Offline, including failure injection. No real accounts or external requests."""

from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, MagicMock, patch
import os
import json
import requests

import newsroom
import schedule_guard as guard
import starboy_engine as sb
import transport
import run_batch
from test_starboy_v4 import story


class Schedule(TestCase):
    def test_slots(self):
        for hour in (7, 13, 17, 19):
            now = datetime(2027, 1, 1, hour, tzinfo=guard.IST)
            key = guard.slot(now, {})
            self.assertTrue(key)
            for m in (0, 15, 45, 104):
                t = (now + timedelta(minutes=m)).astimezone(timezone.utc)
                self.assertEqual(guard.slot(t, {}), key)
                self.assertFalse(guard.slot(t, {"slot_started": key}))
            self.assertFalse(guard.slot(now + timedelta(minutes=105), {}))
            self.assertNotEqual(guard.slot(now + timedelta(days=1), {}), key)

    def test_stale_runs_do_nothing(self):
        with (
            patch.dict(os.environ, GITHUB_EVENT_NAME="schedule", STARBOY_SLOT="old"),
            patch.object(sb, "load_json", return_value={}),
            patch.object(sb, "main") as main,
        ):
            run_batch.run()
            main.assert_not_called()

    def test_backup_morning(self):
        with (
            patch.dict(os.environ, GITHUB_EVENT_NAME="schedule", STARBOY_SLOT="2027-01-01T07:00+05:30"),
            patch.object(sb, "load_json", return_value={}),
            patch.object(sb, "main") as main,
            patch.object(guard, "slot", return_value=os.environ["STARBOY_SLOT"]),
        ):
            run_batch.run()
            main.assert_called_once()
            self.assertEqual(os.environ["STARBOY_CRON"], sb.morning.MORNING_CRON)

    def test_atomic_state_corruption(self):
        with TemporaryDirectory() as d:
            file = Path(d) / "history.json"
            sb.save_json(file, {"titles": ["ok"]})
            with patch.object(os, "replace", side_effect=OSError), self.assertRaises(OSError):
                sb.save_json(file, {})
            self.assertEqual(sb.load_json(file, {}), {"titles": ["ok"]})
            file.write_text("{")
            with self.assertRaises(RuntimeError):
                sb.load_json(file, {})

    def test_partial_delivery(self):
        with TemporaryDirectory() as d:
            file = Path(d) / "history.json"
            a, b = (
                story("India win new hockey championship", 1),
                story("Gukesh announces international chess tournament", 2),
            )
            for item in [a, b]:
                item.update(category="SPORTS", priority=True)
                sb.editorial_score(item)
                sb.audience_score(item)

            def photo(item):
                return sb.Image.new("RGB", (620, 400)), item["url"], item["url"], 1 if item is a else 78231

            with (
                patch.dict(os.environ, STARBOY_ENGINE="SPORTS", STARBOY_SLOT="one"),
                patch.multiple(
                    sb,
                    TELEGRAM_CHAT_ID="test",
                    TELEGRAM_BOT_TOKEN="test",
                    DRY_RUN=False,
                    OUTPUT_DIR=d,
                    HISTORY_FILE=str(file),
                    PENDING_FILE=str(Path(d) / "pending"),
                ),
                patch.object(sb, "independent_queues", return_value={sb.sports: [a, b]}),
                patch.object(sb, "photo_for_story", side_effect=photo),
                patch.object(sb, "send_status"),
                patch.object(sb, "discover_groq_models", return_value=[]),
                patch.object(sb.time, "sleep"),
                patch.object(sb, "send_telegram_card", side_effect=[True, False]),
                self.assertRaises(SystemExit),
            ):
                sb.main()
            data = json.loads(file.read_text())
            self.assertEqual(data["slot_started"], "one")
            self.assertEqual(data["urls"], [a["url"]])

    def test_uncertain_upload_advances(self):
        with TemporaryDirectory() as d:
            file = Path(d) / "history.json"
            a, b = (
                story("India win new hockey championship", 1),
                story("Gukesh announces international chess tournament", 2),
            )
            for item in [a, b]:
                item.update(category="SPORTS", priority=True)
                sb.editorial_score(item)
                sb.audience_score(item)

            def photo(item):
                return sb.Image.new("RGB", (620, 400)), item["url"], item["url"], 1 if item is a else 78231

            def send(index, draft):
                if index == 1:
                    draft["delivery_uncertain"] = True
                    return False
                return True

            with (
                patch.dict(os.environ, STARBOY_ENGINE="SPORTS", STARBOY_SLOT="one"),
                patch.multiple(
                    sb,
                    TELEGRAM_CHAT_ID="test",
                    TELEGRAM_BOT_TOKEN="test",
                    DRY_RUN=False,
                    OUTPUT_DIR=d,
                    HISTORY_FILE=str(file),
                    PENDING_FILE=str(Path(d) / "pending"),
                ),
                patch.object(sb, "independent_queues", return_value={sb.sports: [a, b]}),
                patch.object(sb, "photo_for_story", side_effect=photo),
                patch.object(sb, "send_status"),
                patch.object(sb, "discover_groq_models", return_value=[]),
                patch.object(sb.time, "sleep"),
                patch.object(sb, "send_telegram_card", side_effect=send),
            ):
                cards = sb.main()
            data = json.loads(file.read_text())
            self.assertEqual(data["slot_started"], "one")
            self.assertEqual(data["urls"], [b["url"]])
            self.assertEqual([x["index"] for x in cards], [2])
            self.assertIn(sb.canonical_url(a["url"]), data["uncertain_urls"])


class Reporting(TestCase):
    def test_topic_errors(self):
        for engine, title in [
            (sb.sports, "Former foreign secretary appointed additional NSA for 2-year term | India News"),
            (sb.world, "Jaiswal goes level with Vijay Hazare Trophy record"),
            (sb.tech, "OpenAI CEO welcomes third child"),
            (sb.local, "Gold rate today in Coimbatore, Nagpur and Delhi"),
        ]:
            self.assertFalse(engine.accepts(story(title), sb))
        self.assertTrue(sb.sports.accepts(story("India squad for hockey finals"), sb))

    def test_regional_evidence(self):
        item = story("Chennai Super Kings announce new coach")
        sb.apply_trend_signals(
            [item], [dict(trend_title="Chennai Super Kings", region=geo) for geo in ["GB", "IN-TN"]]
        )
        self.assertEqual(item["trend_strength"], 18)
        self.assertEqual(len(item["trend_matches"]["Chennai Super Kings"]), 2)

    def test_stale_or_generic_trend(self):
        item = story("India cricket squad for next match")
        sb.apply_trend_signals(
            [item],
            [
                dict(trend_title="India"),
                dict(
                    trend_title="cricket squad", trend_time=datetime.now(timezone.utc) - timedelta(days=2)
                ),
            ],
        )
        self.assertFalse(item["trend_matches"])

    def test_text(self):
        item = story("Chennai Metro may open 2 stations")
        self.assertFalse(sb.supported_headline("CHENNAI METRO OPENS 2 STATIONS", item))
        for text in (
            "May open 3 stations",
            "2 million people",
            "Confirmed release",
            "See https://ad.example",
            "@other",
        ):
            self.assertFalse(newsroom.supported(text, item))
        self.assertTrue(newsroom.supported("May open 2 stations", item))

    def test_source_context(self):
        item = story(
            "Helmets made mandatory for two-wheeler riders in Tenkasi district; AI-enabled cameras to be fitted shortly at all important junctions to book violators automatically"
        )
        self.assertIn("TENKASI DISTRICT", sb.source_card(item)["headline"])
        text = item["title"].replace("AI-enabled", "Exception applies only if AI-enabled")
        self.assertEqual(newsroom.display_title(text), text)

    def test_groq_limit(self):
        models = ["one", "two"]
        rate = Mock(status_code=429)
        with (
            patch.object(sb, "GROQ_API_KEY", "test"),
            patch.object(sb.requests, "post", return_value=rate) as post,
        ):
            self.assertIsNone(sb.rewrite_with_groq(story("Chennai Metro launches new trains"), models))
            self.assertEqual(post.call_count, 2)
            self.assertEqual(models, [])

    def test_feedback(self):
        rows = [
            dict(
                tag="SPORTS" if i < 3 else "CHENNAI",
                post_id=str(i),
                published=True,
                reach=1000,
                shares=100 if i < 3 else 1,
                saves=5,
                follows=1,
            )
            for i in range(6)
        ]
        self.assertEqual(newsroom.weights(rows[:5] + [rows[0]]), {})
        self.assertTrue(0 < newsroom.weights(rows)["SPORTS"] <= 4)
        rows[0]["published"] = False
        self.assertFalse(newsroom.weights(rows))

    def test_meme(self):
        self.assertTrue(newsroom.meme_seed("New trailer is out"))
        self.assertFalse(newsroom.meme_seed("Traffic warning after flood"))

    def test_high_resolution(self):
        self.assertEqual(newsroom.srcset({"srcset": "small 200w, large 1080w"}), ["large"])
        self.assertEqual(
            newsroom.rss_images(
                {"media_content": [{"url": "a", "width": "100"}, {"url": "b", "width": "720"}]},
                "https://paper.example",
            ),
            ["https://paper.example/b", "https://paper.example/a"],
        )

    def test_no_callback_consumer(self):
        for file in Path(".github/workflows").glob("*.yml"):
            if file.name in ("approve_check.yml", "starboy.yml"):
                self.assertNotIn("telegram_listener.py", file.read_text())
        self.assertNotIn("getUpdates", Path("run_batch.py").read_text())


class TransportTests(TestCase):
    def test_public_only(self):
        for url in (
            "http://127.0.0.1/test",
            "file:///etc",
            "http://localhost",
            "http://169.254.169.254",
            "https://user@foo.com",
        ):
            with self.assertRaises(ValueError):
                transport.check_url(url)

    def test_get_retry_and_limits(self):
        session = MagicMock()
        with (
            patch.object(transport._local, "session", session, create=True),
            patch.object(transport.time, "sleep"),
        ):
            response = session.get.return_value.__enter__.return_value
            response.is_redirect = False
            response.status_code = 503
            transport.get("https://8.8.8.8", headers={}, timeout=1)
            self.assertEqual(session.get.call_count, 2)
            response.status_code = 200
            response.iter_content.return_value = [b"large"]
            with self.assertRaises(ValueError):
                transport.get("https://8.8.8.8", headers={}, timeout=1, limit=3)
            response.is_redirect = True
            response.headers = {"Location": "http://127.0.0.1/"}
            with self.assertRaises(ValueError):
                transport.get("https://8.8.8.8", headers={}, timeout=1)

    def test_retry_telegram(self):
        with (
            TemporaryDirectory() as d,
            patch.object(sb.time, "sleep"),
            patch.multiple(sb, TELEGRAM_BOT_TOKEN="test", TELEGRAM_CHAT_ID="test"),
        ):
            card = {
                "engine": "MORNING",
                "caption": "Test",
                "hashtags": "#test",
                "source_url": "",
                "photo_source_url": "",
                "image_path": str(Path(d) / "sample.jpg"),
            }
            Path(card["image_path"]).write_bytes(b"fake")
            with patch.object(sb.requests, "post", side_effect=requests.ReadTimeout) as send:
                self.assertFalse(sb.send_telegram_card(1, card))
                self.assertEqual(send.call_count, 1)
            rate = Mock(status_code=429)
            rate.json.return_value = {"parameters": {"retry_after": 1}}
            ok = Mock(status_code=200)
            ok.json.return_value = {"ok": True, "result": {"message_id": 42}}
            with patch.object(sb.requests, "post", side_effect=[rate, ok]) as send:
                self.assertTrue(sb.send_telegram_card(1, card))
                self.assertEqual(send.call_count, 2)


class EditorialRegressions(TestCase):
    def test_buzz_questions(self):
        item = story("Power House: Chiyaan Vikram starrer to release on March 11? Find out")
        item["cinema_kind"] = sb.cinema.classify(item, sb)
        self.assertEqual(sb.section(item), "BUZZ")
        self.assertTrue(sb.review_copy(item)["headline"].endswith("?"))

    def test_match_not_world(self):
        item = story("Dubai derby: Al Wasl vs Al Nasr kick-off, satellite settings")
        self.assertFalse(sb.world.accepts(item, sb))
        self.assertFalse(
            sb.similar_story(
                "Liverpool vs Coventry: Premier League preview, team news, stats",
                "Brentford vs Crystal Palace: Premier League preview, team news, stats",
            )
        )

    def test_foreign_topic_not_local_breakout(self):
        reports = [story("Blue Moon trailer draws a crowd", n) for n in range(2)]
        sb.mark_breakouts(
            reports, [dict(trend_title="Blue Moon", region="US", trend_time=datetime.now(timezone.utc))]
        )
        self.assertFalse(any(r.get("breakout") for r in reports))

    def test_film_name(self):
        for headline, expected in [
            ("PAZHAM NEE APPA, STARRING BALASARAVANAN, GETS FIRST LOOK", "PAZHAM NEE APPA"),
            ("GOVERNMENT DOCTOR: SURIYA UNVEILS GLIMPSE", "GOVERNMENT DOCTOR"),
        ]:
            self.assertEqual(headline[slice(*sb.highlight_span(headline, "TAMIL CINEMA"))], expected)

    def test_metadata_without_draft(self):
        import preview_audit

        with self.assertRaises(ValueError):
            preview_audit.check([dict(index=1, status="APPROVED")])

    def test_tamil_topic_translation(self):
        item = story("Chennai Metro revises train timings")
        sb.apply_trend_signals([item], [dict(trend_title="சென்னை மெட்ரோ", region="IN-TN")])
        self.assertEqual(item["highlight_topics"], ["Chennai Metro"])
        self.assertEqual(item["trend_strength"], 15)


class InsightsImport(TestCase):
    def test_anonymous_insights(self):
        import insights_import
        from io import StringIO

        rows = ["post_id,published,tag,reach,shares,saves,follows"]
        for n in range(6):
            rows.append(
                f"private-{n},true," + ("sports,1000,90,10,5" if n < 3 else "world news,1000,2,0,0")
            )
        result = insights_import.profile(StringIO("\n".join(rows)))
        self.assertGreater(result["SPORTS"], 0)
        self.assertNotIn("private", str(result))
        with patch.dict(os.environ, STARBOY_INSIGHTS=json.dumps({"adjustments": result})):
            self.assertEqual(newsroom.load_feedback(), result)

    def test_extreme_or_invalid_weights(self):
        with patch.dict(os.environ, STARBOY_INSIGHTS='{"adjustments":{"BUZZ":4,"TECH & AI":9}}'):
            self.assertFalse(newsroom.load_feedback())


class CoverageTests(TestCase):
    def test_recent_coverage(self):
        reports = [story("Chennai Metro opens new station in Madurai", n) for n in range(3)]
        reports[1]["published_dt"] -= timedelta(hours=14)
        self.assertEqual(len(sb.story_cluster(reports)[0]["recent_publishers"]), 2)

    def test_targeted_query(self):
        signal = dict(trend_title="மம்மூட்டி", region="IN-TN", trend_time=datetime.now(timezone.utc))
        self.assertIn("Mammootty", sb.targeted_query([signal]))
        self.assertFalse(sb.targeted_query([dict(signal, region="GB")]))
