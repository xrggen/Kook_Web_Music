from html.parser import HTMLParser
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from client_edge.storage import Vault, dpapi
from client_edge.window import Bridge, renderer_html


class ProductTests(unittest.TestCase):
    def test_renderer_is_local_with_no_hosting_configuration(self):
        html=renderer_html()
        self.assertNotIn('/*CLIENT_',html)
        self.assertIn("connect-src 'none'",html)
        self.assertIn('id="login-form"',html)
        self.assertNotIn('id="origin"',html)
        self.assertNotIn('Cloud HTTPS 地址',html)
        self.assertIn('id="page-content" data-view="play"',html)
        self.assertNotIn('id="page-content" data-page=',html)
        self.assertNotIn('id="local-context"',html)
        self.assertNotIn('Bot Token',html)
        self.assertNotIn('配对码',html)
        class IDs(HTMLParser):
            def __init__(self):super().__init__();self.ids=[]
            def handle_starttag(self,tag,attrs):
                for name,value in attrs:
                    if name=='id':self.ids.append(value)
        parser=IDs();parser.feed(html)
        self.assertEqual(len(parser.ids),len(set(parser.ids)))

    def test_foreign_document_cannot_use_bridge(self):
        bridge=Bridge.__new__(Bridge)
        bridge._window=Mock();bridge._window.get_current_url.return_value='https://untrusted.invalid'
        bridge._origin='about:blank'
        for result in [bridge.auth('login',{}),bridge.request('bots.list'),bridge.favorites('list'),bridge.members_watch('b','g','c','w'),bridge.updates('status')]:
            self.assertFalse(result['ok'])

    @unittest.skipUnless(os.name=='nt','DPAPI only on Windows')
    def test_dpapi_product_bound_roundtrip(self):
        raw=b'synthetic-session-only'
        sealed=dpapi(raw)
        self.assertNotIn(raw,sealed)
        self.assertEqual(dpapi(sealed,False),raw)
        damaged=bytearray(sealed);damaged[-1]^=1
        with self.assertRaises(OSError):dpapi(bytes(damaged),False)

    def test_vault_rejects_other_product_without_returning_credentials(self):
        with tempfile.TemporaryDirectory(prefix='client-edge-vault-',dir=os.environ['KOOKMUSIC_QA_SCRATCH']) as folder:
            codec=lambda raw,protect:raw
            vault=Vault(Path(folder),codec)
            vault.save('https://cloud.test',{'kook_session':'synthetic','kook_csrf':'synthetic'})
            self.assertEqual(vault.load()['origin'],'https://cloud.test')
            vault.path.write_text(json.dumps({'product':'old-edge'}))
            with self.assertRaises(ValueError):vault.load()
            vault.clear();self.assertFalse(vault.path.exists())

    def test_close_has_no_audio_side_effect(self):
        bridge=Bridge.__new__(Bridge);bridge._members=Mock();bridge._client=Mock()
        bridge.close();bridge._members.close.assert_called_once();self.assertEqual(bridge._client.mock_calls,[])


if __name__=='__main__':unittest.main()
