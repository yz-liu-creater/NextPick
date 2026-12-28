from unittest import TestCase
from unittest.mock import patch
from nextpick.accounts import preferences
from nextpick.preferences import rows, effective
from nextpick.feedback import respond
from nextpick import models


class Profiles(TestCase):
    def test_previous_and_new_accounts(self):
        text="我会Python、SQL，想探索机器人和语音，喜欢轻量项目，不看课程"
        expected={"技能":"Python、SQL","探索":"机器人、语音","关注":"轻量项目","排除":"课程"}
        self.assertEqual(rows({"background":text}),expected)
        self.assertEqual(rows(preferences(text)),expected)
        self.assertNotIn("Python",str(rows(preferences("想做前端，不看金融"))))

    def test_later_replies_replace(self):
        p=preferences("喜欢做金融工具，熟悉Python")
        f={}
        respond("金融不必每期固定安排",f,[])
        self.assertIn("按需",rows(p,f)["关注"])
        respond("多推金融",f,[])
        self.assertNotIn("按需",rows(p,f)["关注"])
        respond("少推金融",f,[])
        self.assertIn("少推",rows(p,f)["关注"])
        self.assertNotIn("优先",str(rows(p,f)))
        respond("重置反馈",f,[])
        self.assertEqual(rows(p,f),rows(p))

    def test_fields_and_scope(self):
        p=preferences("想做前端，不看金融")
        f={}
        respond("我会 Rust，想探索嵌入式",f,[])
        self.assertEqual(rows(p,f)["技能"],"Rust")
        self.assertEqual(rows(p,f)["探索"],"嵌入式")
        respond("多推金融",f,[])
        current=effective(p,dict(feedback=f))
        self.assertFalse(current["avoid"])
        self.assertIn("金融（优先）",rows(current)["关注"])
        self.assertEqual(p["avoid"],["金融"])
        self.assertNotIn("技能",rows(p))

    def test_model_uses_one_summary(self):
        p=preferences("我会Python，喜欢视觉项目")
        p["feedback"]={"weights":{"vision":-2}}
        item=dict(title="A",family="repo",date="2026-12-28",score=1,niche=False)
        with patch.object(models,"ask",return_value={"picks":[{"id":0,"why":"匹配","plan":"试用"}]}) as ask:
            models.select([item],p,{})
        payload=ask.call_args.args[-1]
        self.assertEqual(payload["preferences"],rows(p))
        self.assertNotIn("notes",payload)
        self.assertNotIn("background",payload)
