import unittest
from unittest.mock import Mock, patch
from telegram_listener import Reviewer


def tap(data="approve_1", message_id=211):
    return {"id":"cb","from":{"id":73},"data":data,"message":{
        "message_id":message_id,"from":{"id":91},"chat":{"id":73,"type":"private"},
        "photo":[{"file_id":"photo"}],"caption":"📰 NEWS #1 | [SPORTS] • REVIEW\n\nSummary\n\n📝 CAPTION\nMatch day\n\n#Sports\n\n🔎 publisher",
        "reply_markup":{"inline_keyboard":[[{"text":"Read","url":"https://example.org"}],
                     [{"callback_data":"approve_1"},{"callback_data":"reject_1"}]]}}}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        lookup=patch("handoff.find_card",return_value=None)
        self.lookup=lookup.start()
        self.addCleanup(lookup.stop)
        self.bot=Reviewer("91:fake","73")
        self.bot.session=Mock()
        self.post=self.bot.session.post
        self.post.return_value.json.return_value={"ok":True,"result":True}

    def test_approval(self):
        self.bot.callback(tap())
        self.assertEqual([c.args[0].split("/")[-1] for c in self.post.call_args_list],
                         ["editMessageCaption","answerCallbackQuery","sendPhoto"])
        payload=self.post.call_args_list[0].kwargs["json"]
        self.assertEqual(payload["caption"],"Match day\n\n#Sports")
        self.assertEqual(payload["message_id"],211)
        self.assertIn("Approved for MUSE",str(payload["reply_markup"]))
        self.assertIn("https://example.org",str(payload["reply_markup"]))
        self.assertTrue(all(c.args[0].startswith("https://api.telegram.org/") for c in self.post.call_args_list))

    def test_repeated_numbers_and_taps(self):
        self.bot.callback(tap())
        self.bot.callback(tap("reject_1"))
        self.bot.callback(tap(message_id=309))
        self.assertEqual(self.bot.decided,{211,309})
        self.assertEqual(self.post.call_count,7)

    def test_reject(self):
        self.bot.callback(tap("reject_1"))
        self.assertTrue(self.post.call_args_list[0].args[0].endswith("/editMessageReplyMarkup"))
        self.assertIn("Rejected",str(self.post.call_args_list[0].kwargs))

    def test_untrusted(self):
        for field in ("from","chat"):
            q=tap()
            q["message"][field]["id"]=10
            self.bot.callback(q)
        self.post.assert_not_called()
        self.bot.callback(tap("approve_4"))
        self.assertEqual(len(self.bot.decided),0)

    def test_morning_and_buzz(self):
        q=tap()
        q["message"]["caption"]="☀️ MORNING #1 • REVIEW\n\nGood morning\n\n#NewDay\n\nOriginal STAR BOY message and artwork."
        self.bot.callback(q)
        self.assertEqual(self.post.call_args_list[0].kwargs["json"]["caption"],"Good morning\n\n#NewDay")
        q=tap(message_id=22)
        q["message"]["caption"]=q["message"]["caption"].replace("[SPORTS]","[BUZZ]")
        self.bot.callback(q)
        self.assertIn("Unconfirmed",self.post.call_args_list[3].kwargs["json"]["caption"])

    def test_failed_edits_do_not_claim_success(self):
        self.post.return_value.json.return_value={"ok":False,"error_code":400}
        self.bot.callback(tap())
        self.assertFalse(self.bot.decided)
        self.assertIn("Could not save",self.post.call_args.kwargs["json"]["text"])

    def test_poll(self):
        with patch.object(self.bot,"call",side_effect=[[{"update_id":21,"callback_query":tap()}],True,True,True,[]]) as call:
            self.bot.poll(20)
            self.bot.poll(0)
            self.assertEqual(call.call_args.kwargs["offset"],22)
            self.assertEqual(self.bot.decided,{211})

    def test_original_jpeg(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            img=Path(folder)/"starboy_20270102_090705_card_1.jpg"
            img.write_bytes(b"sample")
            self.lookup.return_value={"caption":"Complete text","hashtags":"#Sports"}
            with patch("handoff.image_file",return_value=img):
                self.bot.callback(tap())
        self.lookup.assert_called_once_with(211)
        self.assertTrue(self.post.call_args.args[0].endswith("/sendDocument"))
        self.assertEqual(self.post.call_args.kwargs["files"]["document"][0],"MUSE_"+img.name)
        self.assertEqual(self.post.call_args.kwargs["data"],{"chat_id":"73","caption":"Complete text\n\n#Sports"})

    def test_existing_approval_can_be_retrieved(self):
        q=tap("muse_approved")
        q["message"].update(caption="Clean caption",reply_markup={"inline_keyboard":[[{"callback_data":"muse_approved"}]]})
        self.bot.callback(q)
        self.assertTrue(self.post.call_args.args[0].endswith("/sendPhoto"))
        self.assertEqual(self.post.call_args.kwargs["json"],{"chat_id":"73","photo":"photo","caption":"Clean caption"})

    def test_private_only(self):
        q=tap()
        q["message"]["chat"]["type"]="group"
        self.bot.callback(q)
        self.lookup.assert_not_called()
        self.assertEqual(self.post.call_count,2)


class CardEmphasisTests(unittest.TestCase):
    def test_title_and_trend(self):
        import starboy_engine as sb
        for title, expected in [
            ("'JAI BHIM' DUO SURIYA AND TJ GNANAVEL'S NEXT GETS AN INTERESTING TITLE","JAI BHIM"),
            ("‘JAI BHIM’ DUO RETURNS WITH A NEW FILM","JAI BHIM"),
            ("“JAI BHIM” TRAILER RELEASED","JAI BHIM"),
            ("JAI BHIM DUO REUNITES","JAI BHIM"),
            ("'KAITHI 2' GETS A RELEASE DATE","KAITHI 2")]:
            span=sb.highlight_span(title,"TAMIL CINEMA",{}, "BHIM")
            self.assertEqual(title[slice(*span)],expected)
        item={"title":"Chennai Super Kings announce new IPL squad"}
        sb.apply_trend_signals([item],[{"trend_title":"Chennai Super Kings"}])
        text=item["title"].upper()
        self.assertEqual(text[slice(*sb.highlight_span(text,"SPORTS",item))],"CHENNAI SUPER KINGS")

    def test_wrapped_phrase(self):
        import starboy_engine as sb
        draw=Mock()
        draw.textlength.return_value=1
        sb.draw_headline(draw,["'JAI","BHIM' DUO"],sb.load_font(54,True),0,0,60,"TAMIL CINEMA")
        self.assertEqual([c.args[1] for c in draw.text.call_args_list
                          if c.kwargs["fill"]==sb.PALETTE["TAMIL CINEMA"]],["JAI","BHIM"])
