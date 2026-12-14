import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

script = Path(__file__).resolve().parents[1] / 'scripts/generate_seo.py'
spec = importlib.util.spec_from_file_location('generate_seo', script)
seo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seo)

class TestSEO(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for d in ('js', 'data', 'images/shops'):
            (self.root / d).mkdir(parents=True)
        (self.root / seo.LOGO).write_bytes(b'fixture')
        (self.root / 'images/shops/test.jpg').write_bytes(b'fixture')
        self.shops = [{'id': '001', 'name': '店 & A', 'description': '料理', 'status': 'published'}, {'id': '002', 'name': '非公開', 'status': 'draft'}]
        self.save_shops()
        (self.root / 'js/common.js').write_text('const SHOP_DETAIL_PAGES = {"001":"shop-detail-test.html","002":"shop-detail-draft.html"};')
        self.body = '<body><form action="/original"><input value="A"></form><img src="images/shops/test.jpg"></body>'
        for name in seo.PAGES:
            (self.root / name).write_text('<html><head>' + ('<title>既存タイトル</title>' if name != 'events.html' else '') + '</head>\n' + self.body + '</html>')
        (self.root / 'shop-detail-test.html').write_text('<html><head><title>店 &amp; A</title><meta name="description" content="既存の紹介文"></head>\n' + self.body + '</html>')
        (self.root / 'shop-detail-draft.html').write_text('<html><head></head><body>draft</body></html>')

    def save_shops(self):
        (self.root / 'data/shops.json').write_text(json.dumps(self.shops, ensure_ascii=False))

    def test_output_and_idempotence(self):
        urls = seo.generate(self.root)
        self.assertEqual(len(urls), 8)
        self.assertNotIn(seo.SITE + '/shop-detail-draft', urls)
        actual = [e.text for e in ET.parse(self.root / 'sitemap.xml').findall(f'.//{{{seo.NS}}}loc')]
        self.assertEqual(actual, urls)
        shop = self.root / 'shop-detail-test.html'
        source = shop.read_text()
        self.assertIn(self.body, source)
        self.assertIn('店 &amp; A', source)
        self.assertIn(seo.SITE + '/images/shops/test.jpg', source)
        self.assertIn('<title>関係者イベント・観戦会 | FOOTBALL CONNECTION</title>', (self.root / 'events.html').read_text())
        seo.generate(self.root)
        self.assertEqual(shop.read_text(), source)
        self.assertEqual(source.count('rel="canonical"'), 1)
        self.assertEqual(source.count('property="og:title"'), 1)

    def test_noindex(self):
        page = self.root / 'shop-detail-test.html'
        page.write_text(page.read_text().replace('</head>', '<meta name="robots" content="noindex"></head>'))
        urls = seo.generate(self.root)
        self.assertNotIn(seo.SITE + '/shop-detail-test', urls)

    def test_new_published_shop(self):
        self.shops[1]['status'] = 'published'
        self.save_shops()
        self.assertIn(seo.SITE + '/shop-detail-draft', seo.generate(self.root))

    def test_missing_mapping_fails_before_writing(self):
        self.shops.append({'id': '003', 'name': 'missing', 'status': 'published'})
        self.save_shops()
        with self.assertRaisesRegex(ValueError, 'no valid detail page mapping'):
            seo.generate(self.root)
        self.assertFalse((self.root / 'sitemap.xml').exists())

    def test_conflicting_canonical_fails(self):
        page = self.root / 'shops.html'
        page.write_text(page.read_text().replace('</head>', '<link rel="canonical" href="https://example.com/wrong"></head>'))
        with self.assertRaisesRegex(ValueError, 'Conflicting canonical'):
            seo.generate(self.root)
        self.assertFalse((self.root / 'sitemap.xml').exists())

if __name__ == '__main__':
    unittest.main()
