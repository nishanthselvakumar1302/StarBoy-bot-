"""Offline tests. No accounts, API calls or repository state required."""
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import random
import unittest
from unittest.mock import patch
import starboy_engine as sb

NOW = datetime.now(timezone.utc)
IST = timezone(timedelta(hours=5,minutes=30))
DAY = datetime(2027,1,2,7,tzinfo=IST)


def story(title, n=0):
    return dict(title=title,url=f"https://paper{n}.example/article",
                body=title+" This is a synthetic test item with enough context to run the offline checks.",
                published_dt=NOW, image_candidates=[], category="TAMIL_NADU")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for p in [patch.dict(os.environ, {"STARBOY_ENGINE":"all", "STARBOY_CRON":"30 1 * * *"}),
                  patch.multiple(sb, DRY_RUN=False, TELEGRAM_CHAT_ID="test", TELEGRAM_BOT_TOKEN="test",
                                 OUTPUT_DIR=str(self.folder),HISTORY_FILE=str(self.folder/"h.json"),
                                 PENDING_FILE=str(self.folder/"p.json"),USE_SOURCE_IMAGES=True),
                  patch.object(sb.requests,"post",side_effect=AssertionError("Network disabled")),
                  patch.object(sb.requests,"get",side_effect=AssertionError("Network disabled")),
                  patch.object(sb.time,"sleep")]:
            p.start()
            self.addCleanup(p.stop)

    def test_morning(self):
        self.assertTrue(sb.morning.due(DAY,{},sb.morning.MORNING_CRON))
        self.assertFalse(sb.morning.due(DAY,{"morning_date":"2027-01-02"},""))
        for hour in (0,6,12,13,17,19):
            self.assertFalse(sb.morning.due(DAY.replace(hour=hour),{}, ""))
        self.assertFalse(sb.morning.due(DAY,{}, "30 7 * * *"))
        self.assertTrue(sb.morning.due(DAY+timedelta(days=1),{"morning_date":"2027-01-02"},""))
        card = sb.morning.create(DAY,"test",sb)
        with sb.Image.open(card["image_path"]) as image:
            self.assertEqual(image.size,(1080,1080))

    def test_filters(self):
        self.assertFalse(sb.local.accepts(story("Telangana government announces a holiday"),sb))
        self.assertTrue(sb.local.accepts(story("Chennai Metro extends train timings"),sb))
        self.assertTrue(sb.cinema.accepts(story("Rajinikanth unveils first look of new film"),sb))
        self.assertFalse(sb.cinema.accepts(story("Telugu film trailer released in Chennai"),sb))
        self.assertFalse(sb.sports.accepts(story("India match betting odds"),sb))
        self.assertTrue(sb.tech.accepts(story("WhatsApp rolls out new privacy features"),sb))
        self.assertTrue(sb.world.accepts(story("NASA launches mission to Mars"),sb))
        reports = [story("Blue Moon trailer draws a crowd in Chennai",i) for i in range(4)]
        sb.mark_breakouts(reports[:3],[])
        self.assertFalse(sb.focus(reports[0]))
        sb.mark_breakouts(reports,[])
        self.assertTrue(sb.cinema.accepts(reports[0],sb))

    def test_isolation(self):
        def run(e,*args):
            if e is sb.sports: raise RuntimeError("feed outage")
            return [e.key]
        with patch.object(sb,"collect_trends_candidates",return_value=[]),patch.object(sb,"run_engine",side_effect=run):
            queues=sb.independent_queues({},sb.ENGINES)
        self.assertEqual(queues[sb.sports],[])
        self.assertEqual(queues[sb.world],["WORLD"])

    def queues(self):
        queues = {}
        rng=random.Random(1)
        for engine in sb.ENGINES:
            items=[]
            for _ in range(engine.limit+3):
                title=" ".join(str(rng.randrange(1000000)) for _ in range(4))+" testing"
                it=story(title,rng.getrandbits(50))
                it.update(category=engine.key,priority=True)
                sb.editorial_score(it)
                it["audience_score"]=sb.audience_score(it)
                items.append(it)
            queues[engine]=items
        for i in queues[sb.cinema][:2]:
            i["breakout"]={"film":i["title"]}
        return queues

    def test_delivery(self):
        def photo(item):
            return sb.Image.new("RGB",(640,480)),item["url"],item["url"],random.Random(item["url"]).getrandbits(64)
        with patch.object(sb,"independent_queues",return_value=self.queues()),patch.object(
                sb,"discover_groq_models",return_value=[]),patch.object(sb,"photo_for_story",side_effect=photo),patch.object(
                sb,"send_telegram_card", return_value=True) as send,patch.object(sb,"send_status"),patch.object(
                sb.morning,"due",return_value=True):
            cards=sb.main()
        self.assertEqual(send.call_count,32)
        self.assertEqual([d["index"] for d in cards],list(range(1,33)))
        self.assertEqual(Counter(d["engine"] for d in cards),
                         {"MORNING":1,"KOLLYWOOD_VIRAL":10,"TAMIL_NADU":6,"SPORTS":5,"TECH_AI":5,"WORLD":5})
        self.assertEqual(sum(d["tag"]=="TRENDING FILM" for d in cards),1)
        self.assertEqual(sorted(d["editor_rank"] for d in cards if "editor_rank" in d),[1,2,3,4,5])
        self.assertIn("morning_date",json.loads(Path(sb.HISTORY_FILE).read_text()))
        self.assertEqual(len(json.loads(Path(sb.PENDING_FILE).read_text())),32)

    def test_failed_morning_is_retryable(self):
        with patch.object(sb,"independent_queues",return_value={}),patch.object(
                sb.morning,"due",return_value=True),patch.object(sb,"send_telegram_card",return_value=False):
            with self.assertRaises(SystemExit):
                sb.main()
        self.assertFalse(Path(sb.HISTORY_FILE).exists())

    def test_metadata_and_topic(self):
        a = "Anthropic audits data practices following privacy incidents"
        b = "Anthropic explains handling of location data"
        self.assertEqual(sb.tech.event(a),sb.tech.event(b))
        markup = '<script type="application/ld+json">'+json.dumps({
            "@type":"NewsArticle","headline":a, "image":{"url":"/story.jpg"}})+'</script>'
        self.assertEqual(list(sb.article_photos(markup,a,"https://paper.example/")),["https://paper.example/story.jpg"])
        self.assertFalse(list(sb.article_photos(markup,"Unrelated sports story","https://paper.example/")))

    def test_all_engines_from_source_to_queue(self):
        history={"titles":[],"seen":set(),"films":{}}
        samples=["Tamil film Blue Moon announces its first look",
                 "Chennai Metro announces new train timings",
                 "India wins the cricket world cup",
                 "WhatsApp announces new feature for Android",
                 "NASA announces new mission to Mars"]
        for engine,title in zip(sb.ENGINES,samples):
            with patch.object(sb,"discover",return_value=[story(title)]),patch.object(
                    sb,"scrape_article",side_effect=lambda x:x):
                choices=sb.run_engine(engine,history,[])
                self.assertEqual(len(choices),1)
                self.assertLessEqual(choices[0]["audience_score"],100)
                self.assertIn(sb.section(choices[0]),sb.PALETTE)

    def test_buzz(self):
        history = {"seen":set(),"titles":[],"films":{}}
        def check(title,read=True,engine=sb.cinema):
            item=story(title)
            item["article_read"]=read
            return sb.eligible(engine,item,history,True),item
        for t in ("Suriya reportedly joins new Tamil film",
                  "Hindi release on the cards for Irandu Vaanam?",
                  "Rajinikanth rumoured to join the cast of a new film"):
            reason,it=check(t)
            if t.startswith("Hindi"):
                it["url"]="https://www.cinemaexpress.com/tamil/news/2027/Jan/02/irandu-vaanam"
                reason=sb.eligible(sb.cinema,it,history,True)
            self.assertIsNone(reason)
            self.assertEqual(sb.section(it),"BUZZ")
            self.assertIn("Unconfirmed",sb.review_copy(it)["caption"])
            self.assertTrue(sb.review_queue(sb.ranked_items([it])))
        self.assertTrue(check("Tamil film star reportedly dating a director")[0])
        self.assertTrue(check("Tamil film casting rumours surface",False)[0])
        self.assertTrue(check("Chennai Metro reportedly extends timings",engine=sb.local)[0])
        self.assertNotEqual(sb.section(check("Tamil film director denies casting rumours")[1]),"BUZZ")
        self.assertEqual(sb.editor_picks([{"tag":"BUZZ"}]),[])

    def test_highlight(self):
        for tag,text,phrase in (("SPORTS","INDIA TAKES WORLD CUP TITLE","WORLD CUP"),
                                ("WORLD NEWS","NASA LAUNCHES A NEW MISSION","NASA"),
                                ("TECH & AI","WHATSAPP INTRODUCES NEW FEATURES","WHATSAPP"),
                                ("CHENNAI","NEW TRAFFIC DIVERSIONS ON SUNDAY","TRAFFIC DIVERSIONS"),
                                ("BUZZ","IS A SEQUEL IN THE WORKS?","SEQUEL"),
                                ("BOX OFFICE","NEW FILM CROSSES ₹100 CRORE","₹100 CRORE")):
            self.assertEqual(text[slice(*sb.highlight_span(text,tag))],phrase)
        for style in sb.PALETTE:
            if style!="MORNING":
                self.assertTrue(sb.highlight_span("SOMETHING NEW TODAY",style))

    def test_morning_telegram_format(self):
        card=sb.morning.create(DAY,"test",sb)
        with patch.object(sb.requests,"post") as post:
            post.return_value.status_code=200
            post.return_value.json.return_value={"ok":True,"result":{"message_id":123}}
            self.assertTrue(sb.send_telegram_card(1,card))
            self.assertIn("MORNING",post.call_args.kwargs["data"]["caption"])

    def test_buzz_delivery(self):
        item=story("Suriya reportedly joins the cast of a new Tamil film")
        item.update(article_read=True)
        photo=sb.Image.new("RGB",(640,480)),item["url"],item["url"],876452871
        with patch.dict(os.environ,{"STARBOY_ENGINE":"KOLLYWOOD_VIRAL"}),patch.object(
                sb,"collect_trends_candidates",return_value=[]),patch.object(sb,"discover",return_value=[item]),patch.object(
                sb,"scrape_article",side_effect=lambda x:x),patch.object(sb,"photo_for_story",return_value=photo),patch.object(
                sb,"discover_groq_models",return_value=["mock"]),patch.object(sb,"rewrite_with_groq") as rewrite,patch.object(
                sb,"send_telegram_card",return_value=True),patch.object(sb,"send_status"):
            cards=sb.main()
        self.assertEqual(cards[0]["tag"],"BUZZ")
        self.assertEqual(cards[0]["status"],"PENDING")
        self.assertNotIn("editor_rank",cards[0])
        self.assertTrue(cards[0]["highlight"])
        rewrite.assert_not_called()
