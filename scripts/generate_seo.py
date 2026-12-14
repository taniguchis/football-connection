#!/usr/bin/env python3
"""Generate sitemap.xml and missing head metadata for public FC pages at build time.
No third-party dependencies. Never edits page bodies or published store data.
"""
import argparse
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import quote
import xml.etree.ElementTree as ET

SITE = 'https://football-connection.jp'
NS = 'http://www.sitemaps.org/schemas/sitemap/0.9'
MARKER_START = '<!-- FC SEO GENERATED START -->'
MARKER_END = '<!-- FC SEO GENERATED END -->'
GENERATED = re.compile(r'\n  ' + re.escape(MARKER_START) + r'[\s\S]*?' + re.escape(MARKER_END) + r'\n')
PAGES = {
    'index.html': ('FOOTBALL CONNECTION | せっかくなら、アメフト関係者の店に行こう。', '全国のアメフト・フラッグ・タッチフットボール関係者の店・サービスをつなぐFOOTBALL Connection。基本掲載無料。'),
    'shops.html': ('店舗・サービスを探す | FOOTBALL CONNECTION', '全国のフットボール関係者が経営・参画する店舗・サービスを検索。'),
    'events.html': ('関係者イベント・観戦会 | FOOTBALL CONNECTION', 'FOOTBALL Connectionの観戦会・交流会・イベント情報。'),
    'apply.html': ('加盟申込 | FOOTBALL CONNECTION', 'フットボール関係者の店舗・サービスの無料掲載申込。'),
    'referral.html': ('掲載紹介 | FOOTBALL CONNECTION', 'フットボール関係者の店舗・サービスを紹介するページ。'),
    'terms.html': ('利用規約 | FOOTBALL CONNECTION', 'FOOTBALL Connectionの利用規約。'),
    'tokusho.html': ('特定商取引法に基づく表記 | FOOTBALL CONNECTION', 'FOOTBALL Connectionの特定商取引法に基づく表記。'),
}
LOGO = 'images/logo-square.png'

class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.head = False
        self.in_title = False
        self.has_title = False
        self.title = ''
        self.meta = {}
        self.canonicals = []
        self.images = []
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'head':
            self.head = True
        if self.head:
            if tag == 'title':
                self.has_title = self.in_title = True
            elif tag == 'meta':
                key = (a.get('property') or a.get('name') or '').lower()
                if key:
                    self.meta[key] = a.get('content') or ''
            elif tag == 'link' and 'canonical' in (a.get('rel') or '').lower().split():
                self.canonicals.append(a.get('href') or '')
        if tag == 'img':
            self.images.append(a.get('src') or '')

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
        elif tag == 'head':
            self.head = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data

    @property
    def noindex(self):
        return any(re.search(r'\b(noindex|none)\b', self.meta.get(k, ''), re.I) for k in ('robots', 'googlebot'))


def canonical_url(filename):
    # Current public navigation is extensionless (e.g. /shops, /events).
    # Confirm HTTP 200 and no redirects on Netlify preview before merging.
    return SITE + ('/' if filename == 'index.html' else '/' + filename.removesuffix('.html'))


def inventory(root):
    common = (root / 'js/common.js').read_text(encoding='utf-8')
    m = re.search(r'\bconst\s+SHOP_DETAIL_PAGES\s*=\s*(\{[^}]*\})\s*;', common, re.S)
    if not m:
        raise ValueError('SHOP_DETAIL_PAGES mapping not found in js/common.js')
    mapping = json.loads(re.sub(r',\s*}', '}', m.group(1)))
    if not isinstance(mapping, dict):
        raise ValueError('Invalid SHOP_DETAIL_PAGES mapping')
    shops = json.loads((root / 'data/shops.json').read_text(encoding='utf-8'))
    if not isinstance(shops, list):
        raise ValueError('data/shops.json must contain an array')
    pages = dict(PAGES)
    seen_ids = set()
    for shop in shops:
        if shop.get('status') != 'published':
            continue
        shop_id = str(shop.get('id', ''))
        if not shop_id or shop_id in seen_ids:
            raise ValueError(f'Missing or duplicate published shop ID: {shop_id}')
        seen_ids.add(shop_id)
        name = str(shop.get('name') or '').strip()
        if not name:
            raise ValueError(f'Published shop has no name: {shop_id}')
        filename = mapping.get(shop_id, '')
        if not re.fullmatch(r'shop-detail-[a-zA-Z0-9_-]+\.html', filename):
            raise ValueError(f'Published shop {shop_id} has no valid detail page mapping')
        if filename in pages:
            raise ValueError(f'Duplicate page mapping: {filename}')
        pages[filename] = (name + ' | FOOTBALL CONNECTION', str(shop.get('description') or (name + 'の店舗・サービス紹介。')))
    return pages


def attr(value):
    return html.escape(str(value), quote=True)


def enrich(root, filename, defaults, source):
    # Only remove our own marked block; never delete a manually authored tag.
    source = GENERATED.sub('', source)
    page = Page(source)
    if page.noindex:
        print(f'Excluded (noindex): {filename}')
        return None, source
    if not re.search(r'</head\s*>', source, re.I):
        raise ValueError(f'Missing </head>: {filename}')
    url = canonical_url(filename)
    if page.canonicals and page.canonicals != [url]:
        raise ValueError(f'Conflicting canonical in {filename}: {page.canonicals}; expected {url}')
    title = page.title.strip() or defaults[0]
    description = page.meta.get('description', '').strip() or defaults[1]
    tags = []
    if not page.has_title:
        tags.append(f'<title>{html.escape(title)}</title>')
    if 'description' not in page.meta:
        tags.append(f'<meta name="description" content="{attr(description)}">')
    if not page.canonicals:
        tags.append(f'<link rel="canonical" href="{attr(url)}">')
    image = LOGO
    if filename.startswith('shop-detail-'):
        for candidate in page.images:
            if re.fullmatch(r'images/shops/[a-zA-Z0-9_./-]+\.(?:jpe?g|png|webp)', candidate, re.I) and '..' not in Path(candidate).parts and (root / candidate).is_file():
                image = candidate
                break
    if not (root / image).is_file():
        raise ValueError(f'OGP image not found: {image}')
    image_url = SITE + '/' + quote(image, safe='/')
    values = {'og:type': 'website', 'og:site_name': 'FOOTBALL CONNECTION', 'og:locale': 'ja_JP', 'og:title': title, 'og:description': description, 'og:url': url, 'og:image': image_url}
    if 'og:url' in page.meta and page.meta['og:url'] != url:
        raise ValueError(f'Conflicting og:url in {filename}: {page.meta["og:url"]}')
    for key, value in values.items():
        if key not in page.meta:
            tags.append(f'<meta property="{key}" content="{attr(value)}">')
    if 'twitter:card' not in page.meta:
        tags.append('<meta name="twitter:card" content="' + ('summary' if image == LOGO else 'summary_large_image') + '">')
    if tags:
        # Insert after existing head content. Re-running produces identical output.
        block = '\n  ' + MARKER_START + '\n' + '\n'.join('  ' + t for t in tags) + '\n  ' + MARKER_END + '\n'
        source = re.sub(r'</head\s*>', lambda m: block + m.group(0), source, count=1, flags=re.I)
    return url, source


def generate(root):
    pages = inventory(root)
    outputs = {}
    urls = []
    # Validate all files and metadata before writing anything.
    for filename in list(PAGES) + sorted(set(pages) - set(PAGES)):
        defaults = pages[filename]
        path = root / filename
        if not path.is_file():
            raise ValueError(f'Missing public HTML: {filename}')
        url, output = enrich(root, filename, defaults, path.read_text(encoding='utf-8'))
        outputs[path] = output
        if url:
            urls.append(url)
    if len(urls) != len(set(urls)):
        raise ValueError('Duplicate canonical URLs')
    ET.register_namespace('', NS)
    tree = ET.Element(f'{{{NS}}}urlset')
    for url in urls:
        ET.SubElement(ET.SubElement(tree, f'{{{NS}}}url'), f'{{{NS}}}loc').text = url
    ET.indent(tree, space='  ')
    xml = ET.tostring(tree, encoding='utf-8', xml_declaration=True) + b'\n'
    for path, output in outputs.items():
        path.write_text(output, encoding='utf-8')
    (root / 'sitemap.xml').write_bytes(xml)
    print(f'Generated sitemap.xml: {len(urls)} URLs; SEO metadata checked for {len(pages)} HTML files.')
    return urls


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1], help='Site repository root (default: parent of scripts/)')
    args = parser.parse_args()
    generate(args.root.resolve())
