import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from nextpick import connections as c, models
from nextpick.core import complete

class SetupTests(unittest.TestCase):
    def test_three_distinct_items(self):
        a,b,d=[dict(url=str(i),kind="repo",title="test",summary="") for i in range(3)]
        self.assertEqual(complete([a],[a,b,dict(kind="contest",url="4"),d]),[a,b,d])

    def test_api_setup(self):
        body=dict(mode="api",base="https://example.org/v1",key="test-only-secret",model="test-chat")
        vault={}
        with TemporaryDirectory() as td, patch.object(models,"CONFIG",Path(td)/"model.json"), \
             patch("keyring.get_password",side_effect=lambda s,u:vault.get(u)), \
             patch("keyring.set_password",side_effect=lambda s,u,k:vault.update({u:k})), \
             patch("keyring.delete_password",side_effect=lambda s,u:vault.pop(u)), \
             patch("requests.get") as get,patch("requests.post") as post:
            get.return_value.status_code=200
            get.return_value.json.return_value={"data":[{"id":"test-chat"},{"id":"embedding"}]}
            self.assertEqual(c.api_models(body)["models"],["test-chat"])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            post.return_value.json.return_value={"choices":[{"message":{"content":"{}"}}]}
            self.assertFalse(c.configure(body,True)["ok"])
            self.assertFalse(vault)
            post.return_value.json.return_value={"choices":[{"message":{"content":'{"ok":true}'}}]}
            reply=c.configure(body,True)
            self.assertTrue(reply["ok"])
            self.assertNotIn(body["key"],str(reply)+models.CONFIG.read_text())
            self.assertTrue(models.ask(models.config(),"test",{})["ok"])
            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"],"Bearer "+body["key"])
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertTrue(c.forget(body)["ok"])
            self.assertFalse(vault)
            self.assertEqual(models.config()["mode"],"local")
