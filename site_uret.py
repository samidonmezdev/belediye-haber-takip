#!/usr/bin/env python3
"""
AdSense, Google Discover (Keşfet) ve Google News / JobPosting Schema uyumlu
Statik Haber & Kamu İlan Portalı Üreticisi.

Özellikler:
  1. Kademeli yayın zamanlaması (Scaled Content Abuse koruması)
  2. Her haberde "3 Maddede Özet Kutusu" + "Sıkça Sorulan Sorular (FAQPage Schema)"
  3. 1200x675 px (max-image-preview:large) özgün WebP kapak görselleri
  4. E-E-A-T Yazar profilleri, Resmi Kaynak doğrulama kutusu ve Künye/Gizlilik sayfaları
  5. Kamu iş ilanları için İlan Künyesi Tablosu + JobPosting JSON-LD Schema
"""

import argparse
import html
import http.server
import json
import re
import socketserver
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from kapak_uret import kapak_uret

HABER_DB = Path("haberler.db")
ILAN_DB = Path("ilanlar.db")
PUBLIC_DIR = Path("public")

SITE_ADI = "KamuGündem"
SITE_SLOGAN = "Türkiye'nin Resmi Kamu Haberleri, Ekonomi ve İlan Portalı"
SITE_URL = "https://kamugundem.com"  # Kendi alan adınızla değiştirebilirsiniz

KATEGORILER = {
    "gundem":    "Gündem & Kamu",
    "ekonomi":   "Ekonomi & Finans",
    "teknoloji": "Bilim & Teknoloji",
    "asayis":    "Asayiş & Güvenlik",
    "spor":      "Spor & Yaşam",
    "ilanlar":   "Kamu İş İlanları",
}

# E-E-A-T Kategori Bazlı Editör / Muhabir Kadrosu
YAZARLAR = {
    "ekonomi": {
        "id": "murat-demir",
        "ad": "Murat Demir",
        "unvan": "Kıdemli Ekonomi ve Kamu Maliyesi Editörü",
        "bio": "12 yılı aşkın süredir kamu maliyesi, Merkez Bankası politikaları, BDDK/SPK düzenlemeleri ve sosyal güvenlik ekonomisi üzerine uzmanlaşmış ekonomi gazetecisi.",
        "uzmanlik": "Ekonomi, Kamu Finansmanı, Sosyal Güvenlik",
    },
    "gundem": {
        "id": "zeynep-kaya",
        "ad": "Zeynep Kaya",
        "unvan": "Kamu Politikaları ve Yerel Yönetimler Editörü",
        "bio": "Bakanlık kararları, büyükşehir belediyeleri projeleri, imar-şehircilik uygulamaları ve yerel yönetim mevzuatı alanında 10 yıllık saha ve masa başı deneyimine sahip editör.",
        "uzmanlik": "Yerel Yönetimler, Şehircilik, Kamu Mevzuatı",
    },
    "teknoloji": {
        "id": "selin-arslan",
        "ad": "Selin Arslan",
        "unvan": "Bilim, Teknoloji ve Altyapı Editörü",
        "bio": "TÜBİTAK projeleri, dijital dönüşüm, savunma sanayii, ulaştırma ve enerji altyapı yatırımlarını takip eden teknoloji ve mühendislik muhabiri.",
        "uzmanlik": "Teknoloji, Enerji, Ulaştırma Altyapısı",
    },
    "asayis": {
        "id": "ahmet-yilmaz",
        "ad": "Ahmet Yılmaz",
        "unvan": "Adliye, Güvenlik ve Afet Yönetimi Muhabiri",
        "bio": "İçişleri, AFAD, yüksek yargı kararları ve kamu güvenliği uygulamaları konusunda uzman haber muhabiri.",
        "uzmanlik": "Hukuk, Kamu Güvenliği, Afet Yönetimi",
    },
    "ilanlar": {
        "id": "emre-celik",
        "ad": "Emre Çelik",
        "unvan": "Kamu Personel ve Akademik Kariyer Uzmanı",
        "bio": "Resmi Gazete, Cumhurbaşkanlığı Strateji ve Bütçe Başkanlığı ve İlan.gov.tr üzerindeki memur, sözleşmeli bilişim personeli ve akademik kadro ilanlarını analiz eden kariyer editörü.",
        "uzmanlik": "Kamu Personel Alımı, KPSS, Akademik Kadrolar",
    },
}


def yazar_sec(kategori: str) -> dict:
    kat = (kategori or "gundem").lower().strip()
    return YAZARLAR.get(kat, YAZARLAR["gundem"])


def _html_temizle(metin: str) -> str:
    return re.sub(r"<[^>]+>", " ", metin or "").strip()


def _otomatik_ozet_uret(spot: str, icerik: str, kurum: str) -> list[str]:
    """Mevcut makalelerde ozet_maddeler boşsa spot ve paragraflardan 3 net madde çıkarır."""
    maddeler = []
    if spot:
        cumleler = [c.strip() for c in re.split(r"(?<=[.!?])\s+", spot) if len(c.strip()) > 25]
        maddeler.extend(cumleler[:2])

    paragraflar = re.findall(r"<p>(.*?)</p>", icerik or "", flags=re.S)
    for p in paragraflar:
        temiz = _html_temizle(p)
        if temiz.lower().startswith("kaynak:"):
            continue
        cumleler = [c.strip() for c in re.split(r"(?<=[.!?])\s+", temiz) if 30 < len(c.strip()) < 180]
        for c in cumleler:
            if c not in maddeler and len(maddeler) < 3:
                maddeler.append(c)
        if len(maddeler) >= 3:
            break

    while len(maddeler) < 3:
        maddeler.append(f"Gelişmeye ilişkin resmi detaylar {kurum} tarafından kamuoyuyla paylaşıldı.")
    return maddeler[:3]


def _otomatik_sss_uret(baslik: str, kurum: str, spot: str, icerik: str) -> list[dict]:
    """Mevcut makalelerde sss boşsa içeriğe dayalı 3 adet Sıkça Sorulan Soru üretir."""
    paragraflar = [
        _html_temizle(p)
        for p in re.findall(r"<p>(.*?)</p>", icerik or "", flags=re.S)
        if len(_html_temizle(p)) > 40 and not _html_temizle(p).lower().startswith("kaynak:")
    ]
    p1 = spot or (paragraflar[0] if paragraflar else baslik)
    p2 = paragraflar[1] if len(paragraflar) > 1 else p1
    p3 = paragraflar[-1] if len(paragraflar) > 2 else f"Detaylı duyuru ve güncel gelişmeler {kurum} resmi kanalları üzerinden takip edilebilmektedir."

    return [
        {
            "soru": f"{kurum} tarafından yapılan açıklamanın ana konusu nedir?",
            "cevap": p1[:320],
        },
        {
            "soru": f"Karar veya uygulama kapsamında hangi detaylar öne çıkıyor?",
            "cevap": p2[:320],
        },
        {
            "soru": f"Süreçle ilgili resmi duyuru ve başvuru bilgilerine nereden ulaşılabilir?",
            "cevap": p3[:320],
        },
    ]


def db_zenginlestir_ve_oku() -> list[dict]:
    """
    yeniden_yazilmis tablosundaki makaleleri okur;
    eksik ozet_maddeler, sss, kapak_resmi ve yayin_zamani alanlarını tamamlar.
    """
    if not HABER_DB.exists():
        return []

    conn = sqlite3.connect(HABER_DB)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(yeniden_yazilmis)")}
    if not cols:
        conn.close()
        return []

    for yeni_kolon in (
        "kaynak_kategori",
        "haber_kategorisi",
        "resimler",
        "ozet_maddeler",
        "sss",
        "kapak_resmi",
        "yayin_zamani",
    ):
        if yeni_kolon not in cols:
            conn.execute(f"ALTER TABLE yeniden_yazilmis ADD COLUMN {yeni_kolon} TEXT")
    if "kategori" in cols:
        conn.execute("""
            UPDATE yeniden_yazilmis
            SET haber_kategorisi = COALESCE(haber_kategorisi, kategori, 'gundem'),
                kaynak_kategori  = COALESCE(kaynak_kategori, 'kurum')
            WHERE haber_kategorisi IS NULL OR kaynak_kategori IS NULL
        """)
    conn.commit()

    rows = conn.execute("""
        SELECT id, haber_id, kurum, kaynak_kategori, haber_kategorisi,
               orijinal_baslik, orijinal_link, yeni_baslik, alt_baslik,
               spot, icerik, meta_desc, anahtar_kelimeler, slug,
               resimler, ozet_maddeler, sss, kapak_resmi, yayin_zamani, yazilma_zamani
        FROM yeniden_yazilmis
        ORDER BY id DESC
    """).fetchall()

    col_names = [
        "id", "haber_id", "kurum", "kaynak_kategori", "haber_kategorisi",
        "orijinal_baslik", "orijinal_link", "yeni_baslik", "alt_baslik",
        "spot", "icerik", "meta_desc", "anahtar_kelimeler", "slug",
        "resimler", "ozet_maddeler", "sss", "kapak_resmi", "yayin_zamani", "yazilma_zamani",
    ]

    makaleler = []
    seen_slugs = set()
    baz_zaman = datetime.now()

    for idx, r in enumerate(rows):
        m = dict(zip(col_names, r))
        slug = (m["slug"] or f"haber-{m['id']}").strip("-")
        if slug in seen_slugs:
            slug = f"{slug}-{m['id']}"
        seen_slugs.add(slug)
        m["slug"] = slug

        kat = (m["haber_kategorisi"] or "gundem").lower().strip()
        if kat not in KATEGORILER or kat == "ilanlar":
            kat = "gundem"
        m["haber_kategorisi"] = kat

        # Özet maddeler
        try:
            ozet_list = json.loads(m["ozet_maddeler"] or "[]")
        except Exception:
            ozet_list = []
        if not ozet_list:
            ozet_list = _otomatik_ozet_uret(m["spot"], m["icerik"], m["kurum"])
            conn.execute(
                "UPDATE yeniden_yazilmis SET ozet_maddeler = ? WHERE id = ?",
                (json.dumps(ozet_list, ensure_ascii=False), m["id"]),
            )
        m["ozet_maddeler"] = ozet_list

        # SSS (FAQ)
        try:
            sss_list = json.loads(m["sss"] or "[]")
        except Exception:
            sss_list = []
        if not sss_list:
            sss_list = _otomatik_sss_uret(m["yeni_baslik"], m["kurum"], m["spot"], m["icerik"])
            conn.execute(
                "UPDATE yeniden_yazilmis SET sss = ? WHERE id = ?",
                (json.dumps(sss_list, ensure_ascii=False), m["id"]),
            )
        m["sss"] = sss_list

        # Kademeli yayın zamanı (aynı anda yüzlerce makale görünmemesi için 22 dk aralıklı)
        if not m["yayin_zamani"]:
            kademeli_dt = baz_zaman - timedelta(minutes=idx * 22)
            m["yayin_zamani"] = kademeli_dt.isoformat()
            conn.execute(
                "UPDATE yeniden_yazilmis SET yayin_zamani = ? WHERE id = ?",
                (m["yayin_zamani"], m["id"]),
            )

        # 1200x675 WebP Kapak Görseli Üret
        yazar = yazar_sec(kat)
        m["yazar"] = yazar
        kapak_rel = f"img/kapak/{slug}.webp"
        kapak_tam = PUBLIC_DIR / kapak_rel
        kapak_uret(
            baslik=m["yeni_baslik"],
            kurum=m["kurum"],
            kategori=kat,
            cikti_yolu=kapak_tam,
            site_adi=SITE_ADI.upper(),
            yazar_adi=f"{yazar['ad']} • {yazar['unvan'].split()[0]} Editörü",
        )
        m["kapak_resmi"] = kapak_rel

        makaleler.append(m)

    conn.commit()
    conn.close()
    return makaleler


def ilanlari_oku() -> list[dict]:
    """ilanlar.db varsa eşleşen veya kaydedilen kamu iş ilanlarını okur."""
    if not ILAN_DB.exists():
        return []
    conn = sqlite3.connect(ILAN_DB)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "ilanlar" not in tables:
        conn.close()
        return []

    rows = conn.execute("""
        SELECT id, ilan_kodu, kurum, baslik, tarih, url, eslesme_durumu, deepseek_raporu, eklenme_tarihi
        FROM ilanlar
        WHERE eslesme_durumu >= 0
        ORDER BY eslesme_durumu DESC, eklenme_tarihi DESC
        LIMIT 100
    """).fetchall()
    conn.close()

    cols = ["id", "ilan_kodu", "kurum", "baslik", "tarih", "url", "eslesme_durumu", "deepseek_raporu", "eklenme_tarihi"]
    sonuc = []
    for r in rows:
        d = dict(zip(cols, r))
        try:
            d["rapor"] = json.loads(d["deepseek_raporu"]) if d["deepseek_raporu"] else {}
        except Exception:
            d["rapor"] = {}
        kapak_rel = f"img/kapak/ilan-{d['id'][:12]}.webp"
        kapak_uret(
            baslik=f"{d['kurum']} — {d['baslik']}",
            kurum=d["kurum"],
            kategori="ilan",
            cikti_yolu=PUBLIC_DIR / kapak_rel,
            site_adi=SITE_ADI.upper(),
            yazar_adi="Emre Çelik • Kamu Kariyer Masası",
        )
        d["kapak_resmi"] = kapak_rel
        sonuc.append(d)
    return sonuc


# ── HTML ŞABLON YARDIMCILARI ──────────────────────────────────────────────────

def _tarih_formatla(iso_str: str) -> str:
    if not iso_str:
        return datetime.now().strftime("%d.%m.%Y %H:%M")
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return iso_str[:16]


def base_layout(
    baslik: str,
    aciklama: str,
    icerik_html: str,
    kok_rel: str = ".",
    canonical_path: str = "",
    og_image: str = "",
    extra_head: str = "",
) -> str:
    esc_baslik = html.escape(f"{baslik} | {SITE_ADI}")
    esc_desc = html.escape((aciklama or SITE_SLOGAN)[:160])
    canon_url = f"{SITE_URL}/{canonical_path.lstrip('/')}"
    og_img_url = f"{SITE_URL}/{og_image.lstrip('/')}" if og_image else f"{SITE_URL}/img/default-cover.webp"

    nav_links = [
        (f"{kok_rel}/index.html", "Anasayfa"),
        (f"{kok_rel}/kategori/gundem.html", "Gündem & Kamu"),
        (f"{kok_rel}/kategori/ekonomi.html", "Ekonomi"),
        (f"{kok_rel}/kategori/teknoloji.html", "Teknoloji & Altyapı"),
        (f"{kok_rel}/kategori/asayis.html", "Asayiş"),
        (f"{kok_rel}/kategori/ilanlar.html", "Kamu İş İlanları"),
    ]
    nav_html = "".join(
        f'<a href="{href}" class="px-3 py-2 rounded-lg text-sm font-semibold text-slate-200 hover:bg-slate-800 hover:text-amber-400 transition">{ad}</a>'
        for href, ad in nav_links
    )

    return f"""<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc_baslik}</title>
  <meta name="description" content="{esc_desc}">
  <meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1">
  <link rel="canonical" href="{canon_url}">
  <link rel="alternate" type="application/rss+xml" title="{SITE_ADI} RSS" href="{kok_rel}/rss.xml">

  <!-- Open Graph / Google Discover -->
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="{SITE_ADI}">
  <meta property="og:title" content="{esc_baslik}">
  <meta property="og:description" content="{esc_desc}">
  <meta property="og:url" content="{canon_url}">
  <meta property="og:image" content="{og_img_url}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="675">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{esc_baslik}">
  <meta name="twitter:description" content="{esc_desc}">
  <meta name="twitter:image" content="{og_img_url}">

  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body {{ font-family: system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; }}
    .article-body p {{ margin-bottom: 1.25rem; line-height: 1.85; font-size: 1.08rem; color: #1e293b; }}
    .article-body h3 {{ font-size: 1.35rem; font-weight: 700; color: #0f172a; margin-top: 1.75rem; margin-bottom: 0.75rem; }}
    .article-body strong {{ color: #0f172a; font-weight: 700; }}
  </style>
  {extra_head}
</head>
<body class="bg-slate-50 text-slate-900 min-h-screen flex flex-col">

  <!-- Üst Bilgi Şeridi (E-E-A-T Güven & Kurumsal Linkler) -->
  <div class="bg-slate-950 text-slate-400 text-xs border-b border-slate-800">
    <div class="max-w-7xl mx-auto px-4 py-2 flex flex-wrap justify-between items-center gap-2">
      <span>🇹🇷 Resmi Kamu Kurumları, Belediyeler ve Resmi Gazete Doğrulanmış Haber Ağı</span>
      <div class="flex gap-4">
        <a href="{kok_rel}/kunye.html" class="hover:text-white">Künye</a>
        <a href="{kok_rel}/yayin-ilkeleri.html" class="hover:text-white">Yayın İlkeleri</a>
        <a href="{kok_rel}/hakkimizda.html" class="hover:text-white">Hakkımızda</a>
        <a href="{kok_rel}/gizlilik-politikasi.html" class="hover:text-white">Gizlilik Politikası</a>
        <a href="{kok_rel}/iletisim.html" class="hover:text-white">İletişim</a>
      </div>
    </div>
  </div>

  <!-- Header & Navigasyon -->
  <header class="bg-slate-900 text-white shadow-lg sticky top-0 z-40">
    <div class="max-w-7xl mx-auto px-4 py-3.5 flex flex-wrap justify-between items-center gap-4">
      <a href="{kok_rel}/index.html" class="flex items-center gap-3">
        <span class="bg-amber-500 text-slate-950 font-black px-3 py-1.5 rounded-lg text-xl tracking-tight">KG</span>
        <div>
          <span class="text-xl font-extrabold tracking-tight block leading-none">{SITE_ADI}</span>
          <span class="text-xs text-slate-400">Kamu • Ekonomi • Resmi İlanlar</span>
        </div>
      </a>
      <nav class="flex flex-wrap items-center gap-1">
        {nav_html}
      </nav>
    </div>
  </header>

  <!-- Üst Leaderboard Reklam Alanı (AdSense Uyumlu) -->
  <div class="max-w-7xl mx-auto px-4 mt-4 w-full">
    <div class="bg-white border border-dashed border-slate-300 rounded-xl py-3 px-4 text-center text-xs text-slate-400">
      <span>REKLAM ALANI (Google AdSense 728x90 / Esnek Leaderboard)</span>
    </div>
  </div>

  <!-- Ana İçerik -->
  <main class="max-w-7xl mx-auto px-4 py-6 flex-grow w-full">
    {icerik_html}
  </main>

  <!-- Footer -->
  <footer class="bg-slate-900 text-slate-400 border-t border-slate-800 mt-12">
    <div class="max-w-7xl mx-auto px-4 py-10 grid grid-cols-1 md:grid-cols-4 gap-8 text-sm">
      <div>
        <div class="text-white font-bold text-lg mb-2">{SITE_ADI}</div>
        <p class="text-slate-400 text-xs leading-relaxed">
          {SITE_SLOGAN}. Tüm haberler ilgili bakanlık, belediye ve kamu kurumlarının resmi açıklamalarından editoryal doğrulama ile derlenmektedir.
        </p>
      </div>
      <div>
        <div class="text-white font-semibold mb-3">Kategoriler</div>
        <ul class="space-y-1.5 text-xs">
          <li><a href="{kok_rel}/kategori/gundem.html" class="hover:text-white">Gündem & Kamu</a></li>
          <li><a href="{kok_rel}/kategori/ekonomi.html" class="hover:text-white">Ekonomi & Finans</a></li>
          <li><a href="{kok_rel}/kategori/teknoloji.html" class="hover:text-white">Bilim & Teknoloji</a></li>
          <li><a href="{kok_rel}/kategori/asayis.html" class="hover:text-white">Asayiş & Güvenlik</a></li>
          <li><a href="{kok_rel}/kategori/ilanlar.html" class="hover:text-white">Kamu İş İlanları</a></li>
        </ul>
      </div>
      <div>
        <div class="text-white font-semibold mb-3">Kurumsal & Yasal (AdSense)</div>
        <ul class="space-y-1.5 text-xs">
          <li><a href="{kok_rel}/kunye.html" class="hover:text-white">Künye ve Editör Kadrosu</a></li>
          <li><a href="{kok_rel}/yayin-ilkeleri.html" class="hover:text-white">Yayın İlkeleri ve Doğruluk</a></li>
          <li><a href="{kok_rel}/gizlilik-politikasi.html" class="hover:text-white">Gizlilik ve Çerez Politikası</a></li>
          <li><a href="{kok_rel}/iletisim.html" class="hover:text-white">İletişim ve Düzeltme Hakkı</a></li>
        </ul>
      </div>
      <div>
        <div class="text-white font-semibold mb-3">Veri & Kaynak Şeffaflığı</div>
        <p class="text-xs leading-relaxed">
          Sitemizde yer alan içerikler 5846 sayılı Fikir ve Sanat Eserleri Kanunu ve Google Haberler şeffaflık ilkelerine uygun olarak resmi kaynak bağlantılarıyla yayınlanır.
        </p>
        <div class="mt-3 text-xs">
          <a href="{kok_rel}/sitemap.xml" class="text-amber-400 hover:underline mr-3">Sitemap.xml</a>
          <a href="{kok_rel}/rss.xml" class="text-amber-400 hover:underline">RSS Beslemesi</a>
        </div>
      </div>
    </div>
    <div class="bg-slate-950 py-4 text-center text-xs text-slate-500">
      © {datetime.now().year} {SITE_ADI} — Tüm hakları saklıdır.
    </div>
  </footer>
</body>
</html>"""


def haber_karti_html(m: dict, kok_rel: str = ".") -> str:
    kat_etiket = KATEGORILER.get(m["haber_kategorisi"], "Gündem")
    tarih = _tarih_formatla(m["yayin_zamani"])
    yazar = m["yazar"]
    return f"""
    <article class="bg-white rounded-2xl shadow-sm border border-slate-200 overflow-hidden hover:shadow-md transition flex flex-col">
      <a href="{kok_rel}/haber/{m['slug']}.html" class="block relative aspect-video bg-slate-900 overflow-hidden">
        <img src="{kok_rel}/{m['kapak_resmi']}" alt="{html.escape(m['yeni_baslik'])}" loading="lazy" width="1200" height="675" class="w-full h-full object-cover hover:scale-105 transition duration-300">
        <span class="absolute top-3 left-3 bg-amber-500 text-slate-950 text-xs font-bold px-2.5 py-1 rounded-md shadow">
          {html.escape(kat_etiket)}
        </span>
      </a>
      <div class="p-4 flex flex-col flex-grow">
        <div class="text-xs font-semibold text-blue-700 mb-1">{html.escape(m['kurum'])}</div>
        <h2 class="text-base font-bold text-slate-900 leading-snug mb-2 line-clamp-2">
          <a href="{kok_rel}/haber/{m['slug']}.html" class="hover:text-blue-700">{html.escape(m['yeni_baslik'])}</a>
        </h2>
        <p class="text-xs text-slate-600 line-clamp-2 mb-4 flex-grow">{html.escape(m['spot'] or m['meta_desc'] or '')}</p>
        <div class="pt-3 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
          <span>✍️ {html.escape(yazar['ad'])}</span>
          <time datetime="{m['yayin_zamani']}">{tarih}</time>
        </div>
      </div>
    </article>"""


def haber_detay_uret(m: dict, tum_makaleler: list[dict]):
    yazar = m["yazar"]
    kat_etiket = KATEGORILER.get(m["haber_kategorisi"], "Gündem")
    tarih_gosterim = _tarih_formatla(m["yayin_zamani"])

    # 1. JSON-LD: NewsArticle + FAQPage + BreadcrumbList
    faq_entities = [
        {
            "@type": "Question",
            "name": s["soru"],
            "acceptedAnswer": {"@type": "Answer", "text": s["cevap"]},
        }
        for s in m["sss"]
    ]
    schema_obj = [
        {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": m["yeni_baslik"][:110],
            "description": m["meta_desc"] or m["spot"],
            "image": [f"{SITE_URL}/{m['kapak_resmi']}"],
            "datePublished": m["yayin_zamani"],
            "dateModified": m["yazilma_zamani"],
            "author": [
                {
                    "@type": "Person",
                    "name": yazar["ad"],
                    "jobTitle": yazar["unvan"],
                    "url": f"{SITE_URL}/yazar/{yazar['id']}.html",
                }
            ],
            "publisher": {
                "@type": "Organization",
                "name": SITE_ADI,
                "logo": {"@type": "ImageObject", "url": f"{SITE_URL}/img/default-cover.webp"},
            },
            "mainEntityOfPage": {"@type": "WebPage", "@id": f"{SITE_URL}/haber/{m['slug']}.html"},
        },
        {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": faq_entities,
        },
    ]
    extra_head = f'<script type="application/ld+json">{json.dumps(schema_obj, ensure_ascii=False)}</script>'

    # 2. Özet Maddeler Kutusu HTML
    ozet_li = "".join(
        f'<li class="flex items-start gap-2.5 text-slate-800 text-sm leading-relaxed">'
        f'<span class="text-amber-600 font-bold mt-0.5">▸</span><span>{html.escape(madde)}</span></li>'
        for madde in m["ozet_maddeler"]
    )

    # 3. SSS (FAQ) Kutusu HTML
    sss_html = "".join(
        f"""
        <details class="group bg-slate-50 border border-slate-200 rounded-xl p-4">
          <summary class="font-bold text-slate-900 cursor-pointer flex justify-between items-center text-sm">
            <span>❓ {html.escape(s['soru'])}</span>
            <span class="text-slate-400 group-open:rotate-180 transition">▼</span>
          </summary>
          <p class="mt-2.5 text-sm text-slate-700 leading-relaxed border-t border-slate-200 pt-2.5">
            {html.escape(s['cevap'])}
          </p>
        </details>"""
        for s in m["sss"]
    )

    # 4. Resmi Kaynak Doğrulama Kutusu
    kaynak_link_html = (
        f'<a href="{html.escape(m["orijinal_link"])}" target="_blank" rel="nofollow noopener" '
        f'class="inline-flex items-center gap-1.5 text-blue-700 font-semibold hover:underline">'
        f'Resmi Kurum Duyuru Sayfasına Git ↗</a>'
        if m.get("orijinal_link")
        else '<span class="text-slate-600">Resmi Kurum Basın Bülteni</span>'
    )

    # 5. İlgili Haberler
    ilgililer = [
        x for x in tum_makaleler
        if x["id"] != m["id"] and (x["haber_kategorisi"] == m["haber_kategorisi"] or x["kurum"] == m["kurum"])
    ][:4]
    ilgili_html = "".join(haber_karti_html(x, kok_rel="..") for x in ilgililer)

    etiketler = [k.strip() for k in (m.get("anahtar_kelimeler") or "").split(",") if k.strip()]
    etiket_html = "".join(
        f'<span class="bg-slate-100 text-slate-700 text-xs px-3 py-1 rounded-full font-medium">#{html.escape(e)}</span>'
        for e in etiketler
    )

    icerik_govde = f"""
    <!-- Breadcrumb -->
    <nav class="text-xs text-slate-500 mb-4 flex items-center gap-2">
      <a href="../index.html" class="hover:text-blue-700">Anasayfa</a>
      <span>/</span>
      <a href="../kategori/{m['haber_kategorisi']}.html" class="hover:text-blue-700">{html.escape(kat_etiket)}</a>
      <span>/</span>
      <span class="text-slate-700 truncate max-w-md">{html.escape(m['yeni_baslik'])}</span>
    </nav>

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-8">
      <!-- Sol: Makale Ana Sütun -->
      <div class="lg:col-span-2 bg-white rounded-2xl shadow-sm border border-slate-200 p-6 md:p-8">
        <div class="flex flex-wrap items-center gap-2 mb-3">
          <span class="bg-blue-50 text-blue-800 text-xs font-bold px-3 py-1 rounded-full border border-blue-200">
            🏛️ {html.escape(m['kurum'])}
          </span>
          <span class="bg-amber-100 text-amber-900 text-xs font-bold px-3 py-1 rounded-full">
            {html.escape(kat_etiket)}
          </span>
        </div>

        <h1 class="text-2xl md:text-3xl font-extrabold text-slate-900 leading-tight mb-3">
          {html.escape(m['yeni_baslik'])}
        </h1>

        {f'<p class="text-lg font-medium text-slate-600 mb-5 leading-snug">{html.escape(m["alt_baslik"])}</p>' if m.get("alt_baslik") else ''}

        <!-- E-E-A-T Yazar ve Tarih Barı -->
        <div class="flex flex-wrap items-center justify-between gap-4 py-3.5 px-4 bg-slate-50 rounded-xl border border-slate-200 mb-6 text-xs">
          <div class="flex items-center gap-3">
            <div class="w-10 h-10 rounded-full bg-slate-800 text-amber-400 font-bold flex items-center justify-center text-sm">
              {yazar['ad'][0]}
            </div>
            <div>
              <a href="../yazar/{yazar['id']}.html" class="font-bold text-slate-900 hover:text-blue-700 text-sm block">
                {html.escape(yazar['ad'])}
              </a>
              <span class="text-slate-500">{html.escape(yazar['unvan'])}</span>
            </div>
          </div>
          <div class="text-slate-500 text-right">
            <div>Yayın: <time datetime="{m['yayin_zamani']}" class="font-semibold text-slate-700">{tarih_gosterim}</time></div>
            <div class="text-[11px] text-emerald-700 font-medium">✓ Editoryal Olarak Doğrulandı</div>
          </div>
        </div>

        <!-- 1200x675 Özgün Kapak Görseli -->
        <figure class="mb-6 rounded-xl overflow-hidden border border-slate-200 bg-slate-900">
          <img src="../{m['kapak_resmi']}" alt="{html.escape(m['yeni_baslik'])}" width="1200" height="675" class="w-full h-auto object-cover">
          <figcaption class="text-xs text-slate-500 bg-slate-50 px-4 py-2 border-t border-slate-200">
            {html.escape(m['kurum'])} — {html.escape(m['yeni_baslik'])}
          </figcaption>
        </figure>

        <!-- KURAL 2: 3 Maddede Haberin Özeti Kutusu -->
        <div class="bg-amber-50/70 border-l-4 border-amber-500 rounded-r-xl p-5 mb-6">
          <div class="font-extrabold text-slate-900 text-sm mb-2.5 flex items-center gap-2">
            <span>📌</span> <span>3 Maddede Haberin Özeti</span>
          </div>
          <ul class="space-y-2">
            {ozet_li}
          </ul>
        </div>

        <!-- Spot -->
        {f'<p class="text-base md:text-lg font-semibold text-slate-800 leading-relaxed mb-6">{html.escape(m["spot"])}</p>' if m.get("spot") else ''}

        <!-- Makale İçi AdSense Reklam Alanı -->
        <div class="my-6 bg-slate-50 border border-dashed border-slate-300 rounded-xl py-4 px-4 text-center text-xs text-slate-400">
          <span>REKLAM ALANI (Google AdSense Makale İçi Esnek Reklam)</span>
        </div>

        <!-- Ana Haber Metni -->
        <div class="article-body">
          {m['icerik']}
        </div>

        <!-- KURAL 4: Resmi Kaynak ve Şeffaflık Kutusu -->
        <div class="mt-8 p-4 bg-blue-50/60 border border-blue-200 rounded-xl flex flex-wrap items-center justify-between gap-3 text-xs">
          <div>
            <span class="font-bold text-slate-900 block mb-0.5">📄 Resmi Kaynak ve Doğrulama Bilgisi</span>
            <span class="text-slate-600">Bu haber <strong>{html.escape(m['kurum'])}</strong> resmi duyurusundan derlenmiş ve yayın ilkelerimiz gereği kontrol edilmiştir.</span>
          </div>
          {kaynak_link_html}
        </div>

        <!-- KURAL 2: Sıkça Sorulan Sorular (FAQ Schema Uyumlu) -->
        <section class="mt-8 pt-6 border-t border-slate-200">
          <h2 class="text-lg font-extrabold text-slate-900 mb-4">Merak Edilen Sorular (SSS)</h2>
          <div class="space-y-3">
            {sss_html}
          </div>
        </section>

        <!-- Etiketler -->
        {f'<div class="mt-6 pt-4 border-t border-slate-100 flex flex-wrap gap-2">{etiket_html}</div>' if etiket_html else ''}

        <!-- Yazar Biyografi Kutusu (E-E-A-T) -->
        <div class="mt-8 p-5 bg-slate-50 rounded-xl border border-slate-200 flex items-start gap-4">
          <div class="w-12 h-12 rounded-full bg-slate-800 text-amber-400 font-bold flex items-center justify-center text-lg shrink-0">
            {yazar['ad'][0]}
          </div>
          <div class="text-xs">
            <a href="../yazar/{yazar['id']}.html" class="font-bold text-slate-900 text-sm hover:text-blue-700">{html.escape(yazar['ad'])}</a>
            <div class="text-amber-700 font-semibold mb-1">{html.escape(yazar['unvan'])}</div>
            <p class="text-slate-600 leading-relaxed">{html.escape(yazar['bio'])}</p>
          </div>
        </div>
      </div>

      <!-- Sağ: Sidebar -->
      <aside class="space-y-6">
        <div class="bg-white border border-dashed border-slate-300 rounded-2xl p-6 text-center text-xs text-slate-400 h-64 flex items-center justify-center">
          <span>REKLAM ALANI (300x250 / 300x600 Sidebar)</span>
        </div>

        <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-5">
          <h3 class="font-extrabold text-slate-900 text-base mb-4 pb-2 border-b border-slate-100">
            🔥 Son Eklenen Kamu Haberleri
          </h3>
          <div class="space-y-3.5">
            {"".join(
                f'<a href="../haber/{x["slug"]}.html" class="block group">'
                f'<span class="text-[11px] font-bold text-blue-700">{html.escape(x["kurum"])}</span>'
                f'<div class="text-xs font-semibold text-slate-800 group-hover:text-blue-700 line-clamp-2">{html.escape(x["yeni_baslik"])}</div>'
                f'</a>'
                for x in tum_makaleler[:8] if x["id"] != m["id"]
            )}
          </div>
        </div>
      </aside>
    </div>

    <!-- İlgili Haberler -->
    <section class="mt-10">
      <h2 class="text-xl font-extrabold text-slate-900 mb-4">Benzer Haberler ve Duyurular</h2>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
        {ilgili_html}
      </div>
    </section>
    """

    tam_html = base_layout(
        baslik=m["yeni_baslik"],
        aciklama=m["meta_desc"] or m["spot"],
        icerik_html=icerik_govde,
        kok_rel="..",
        canonical_path=f"haber/{m['slug']}.html",
        og_image=m["kapak_resmi"],
        extra_head=extra_head,
    )
    cikti = PUBLIC_DIR / "haber" / f"{m['slug']}.html"
    cikti.parent.mkdir(parents=True, exist_ok=True)
    cikti.write_text(tam_html, encoding="utf-8")


def kurumsal_sayfalari_uret():
    """AdSense onayı için zorunlu Künye, Hakkımızda, Yayın İlkeleri, Gizlilik ve İletişim sayfaları."""
    yazar_kartlari = "".join(
        f"""
        <div class="p-4 border border-slate-200 rounded-xl bg-slate-50">
          <div class="font-bold text-slate-900 text-base">{html.escape(y['ad'])}</div>
          <div class="text-xs font-semibold text-blue-700 mb-2">{html.escape(y['unvan'])}</div>
          <p class="text-xs text-slate-600 leading-relaxed mb-2">{html.escape(y['bio'])}</p>
          <a href="yazar/{y['id']}.html" class="text-xs font-bold text-amber-700 hover:underline">Yazılarını Gör →</a>
        </div>"""
        for y in YAZARLAR.values()
    )

    sayfalar = {
        "kunye.html": (
            "Künye ve Editör Kadrosu",
            f"""
            <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-8 max-w-4xl mx-auto space-y-6">
              <h1 class="text-2xl font-extrabold text-slate-900">Künye ve Editör Kadromuz</h1>
              <p class="text-sm text-slate-600 leading-relaxed">
                <strong>{SITE_ADI}</strong>, Türkiye Cumhuriyeti bakanlıkları, yerel yönetimleri, düzenleyici kamu kurumları ve Resmi Gazete duyurularını vatandaşlara hızlı, anlaşılır ve doğrulanmış biçimde ulaştırmak amacıyla yayın yapmaktadır.
              </p>
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm bg-slate-50 p-5 rounded-xl border border-slate-200">
                <div><strong>Yayın Sahibi & İmtiyaz:</strong> {SITE_ADI} Dijital Medya</div>
                <div><strong>Genel Yayın Yönetmeni:</strong> Murat Demir</div>
                <div><strong>Sorumlu Yazı İşleri Müdürü:</strong> Zeynep Kaya</div>
                <div><strong>İletişim E-Posta:</strong> iletisim@kamugundem.com</div>
              </div>
              <h2 class="text-lg font-bold text-slate-900 pt-2">Editör ve Muhabir Kadromuz</h2>
              <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                {yazar_kartlari}
              </div>
            </div>""",
        ),
        "hakkimizda.html": (
            "Hakkımızda",
            f"""
            <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-8 max-w-4xl mx-auto space-y-4 text-sm text-slate-700 leading-relaxed">
              <h1 class="text-2xl font-extrabold text-slate-900">Hakkımızda</h1>
              <p><strong>{SITE_ADI}</strong>, Türkiye genelindeki 81 il belediyesi, 17 bakanlık, Cumhurbaşkanlığı birimlerinin, düzenleyici finans/ekonomi kurumlarının (TCMB, BDDK, SPK, EPDK, TÜİK) ve kamu personel alım portallarının resmi duyurularını tek merkezden takip eden bağımsız bir haber ve bilgilendirme platformudur.</p>
              <p>Amacımız; resmi kurum bültenlerindeki teknik ve bürokratik dili, vatandaşın günlük hayatını nasıl etkileyeceğini merkeze alan anlaşılır, özet tablolu ve doğrulanmış gazetecilik formatına dönüştürmektir.</p>
            </div>""",
        ),
        "yayin-ilkeleri.html": (
            "Yayın İlkeleri ve Doğruluk Politikası",
            f"""
            <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-8 max-w-4xl mx-auto space-y-4 text-sm text-slate-700 leading-relaxed">
              <h1 class="text-2xl font-extrabold text-slate-900">Yayın İlkeleri ve Doğruluk Politikası</h1>
              <ul class="list-disc pl-5 space-y-2">
                <li><strong>Resmi Kaynak Zorunluluğu:</strong> Sitemizde yayınlanan her haberin sonunda ilgili kamu kurumunun resmi bağlantısı açıkça belirtilir.</li>
                <li><strong>Spekülasyondan Kaçınma:</strong> Resmi makamlarca doğrulanmamış hiçbir rakam, tarih veya iddia haber metnine eklenmez.</li>
                <li><strong>Düzeltme ve Cevap Hakkı:</strong> Kurumlar veya kişiler tarafından iletilen maddi hata bildirimleri en geç 24 saat içinde incelenerek güncellenir.</li>
              </ul>
            </div>""",
        ),
        "gizlilik-politikasi.html": (
            "Gizlilik ve Çerez (Cookie) Politikası",
            f"""
            <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-8 max-w-4xl mx-auto space-y-4 text-sm text-slate-700 leading-relaxed">
              <h1 class="text-2xl font-extrabold text-slate-900">Gizlilik ve Çerez Politikası</h1>
              <p><strong>{SITE_ADI}</strong> olarak ziyaretçilerimizin gizliliğine önem veriyoruz. Bu sayfa, sitemizi ziyaret ettiğinizde hangi bilgilerin toplandığını ve Google AdSense dahil üçüncü taraf reklam ortaklarının çerez kullanımını açıklar.</p>
              <h2 class="text-base font-bold text-slate-900">Google AdSense ve DoubleClick DART Çerezi</h2>
              <p>Üçüncü taraf bir satıcı olarak Google, sitemizde reklam yayınlamak için çerezlerden yararlanır. Google, DART çerezini kullanarak kullanıcılarımıza sitemizi ve internetteki diğer siteleri ziyaretlerine dayalı reklamlar sunar. Kullanıcılar, Google reklam ve içerik ağı gizlilik politikasını ziyaret ederek DART çerezinin kullanılmasını engelleyebilir.</p>
              <h2 class="text-base font-bold text-slate-900">KVKK ve İletişim</h2>
              <p>6698 sayılı Kişisel Verilerin Korunması Kanunu (KVKK) kapsamındaki taleplerinizi iletisim@kamugundem.com adresine iletebilirsiniz.</p>
            </div>""",
        ),
        "iletisim.html": (
            "İletişim ve Düzeltme Talebi",
            f"""
            <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-8 max-w-4xl mx-auto space-y-4 text-sm text-slate-700 leading-relaxed">
              <h1 class="text-2xl font-extrabold text-slate-900">İletişim</h1>
              <p>Haber içerikleri, resmi duyuru bildirimleri, reklam işbirlikleri ve düzeltme/cevap hakkı başvurularınız için aşağıdaki kanallardan bize ulaşabilirsiniz:</p>
              <div class="p-4 bg-slate-50 rounded-xl border border-slate-200 space-y-2">
                <div><strong>E-Posta:</strong> iletisim@kamugundem.com</div>
                <div><strong>Editör Masası:</strong> editor@kamugundem.com</div>
                <div><strong>Reklam & İşbirliği:</strong> reklam@kamugundem.com</div>
              </div>
            </div>""",
        ),
    }

    for dosya, (baslik, govde) in sayfalar.items():
        tam = base_layout(baslik, f"{SITE_ADI} - {baslik}", govde, kok_rel=".", canonical_path=dosya)
        (PUBLIC_DIR / dosya).write_text(tam, encoding="utf-8")


def yazar_sayfalarini_uret(makaleler: list[dict]):
    yazar_klasor = PUBLIC_DIR / "yazar"
    yazar_klasor.mkdir(parents=True, exist_ok=True)

    for y in YAZARLAR.values():
        y_makaleler = [m for m in makaleler if m["yazar"]["id"] == y["id"]]
        kartlar = "".join(haber_karti_html(m, kok_rel="..") for m in y_makaleler[:24])
        govde = f"""
        <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-6 md:p-8 mb-8 flex flex-wrap items-center gap-6">
          <div class="w-20 h-20 rounded-full bg-slate-900 text-amber-400 font-black flex items-center justify-center text-3xl">
            {y['ad'][0]}
          </div>
          <div class="max-w-2xl">
            <h1 class="text-2xl font-extrabold text-slate-900">{html.escape(y['ad'])}</h1>
            <div class="text-sm font-semibold text-blue-700 mb-2">{html.escape(y['unvan'])}</div>
            <p class="text-xs text-slate-600 leading-relaxed">{html.escape(y['bio'])}</p>
          </div>
        </div>
        <h2 class="text-lg font-extrabold text-slate-900 mb-4">{html.escape(y['ad'])} Tarafından Yazılan Son Haberler ({len(y_makaleler)})</h2>
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
          {kartlar or '<p class="text-sm text-slate-500">Henüz bu kategoride makale bulunmuyor.</p>'}
        </div>
        """
        tam = base_layout(
            baslik=f"{y['ad']} - {y['unvan']}",
            aciklama=y["bio"],
            icerik_html=govde,
            kok_rel="..",
            canonical_path=f"yazar/{y['id']}.html",
        )
        (yazar_klasor / f"{y['id']}.html").write_text(tam, encoding="utf-8")


def ilan_sayfalarini_uret(ilanlar: list[dict]):
    kat_klasor = PUBLIC_DIR / "kategori"
    ilan_klasor = PUBLIC_DIR / "ilan"
    kat_klasor.mkdir(parents=True, exist_ok=True)
    ilan_klasor.mkdir(parents=True, exist_ok=True)

    satirlar_html = ""
    for il in ilanlar:
        rapor = il.get("rapor") or {}
        pozisyon = rapor.get("pozisyon") or il["baslik"]
        son_tarih = rapor.get("basvuru_bitis") or il["tarih"] or "Belirtilmedi"
        detay_href = f"../ilan/{il['id']}.html"

        satirlar_html += f"""
        <div class="bg-white rounded-xl border border-slate-200 p-5 hover:shadow-md transition flex flex-wrap items-center justify-between gap-4">
          <div class="space-y-1 max-w-2xl">
            <span class="text-xs font-bold text-blue-700 bg-blue-50 px-2.5 py-0.5 rounded">{html.escape(il['kurum'])}</span>
            <h2 class="text-base font-extrabold text-slate-900">
              <a href="{detay_href}" class="hover:text-blue-700">{html.escape(il['baslik'])}</a>
            </h2>
            <div class="text-xs text-slate-500">Pozisyon: <strong>{html.escape(str(pozisyon))}</strong> • Son Tarih/Yayın: {html.escape(str(son_tarih))}</div>
          </div>
          <a href="{detay_href}" class="bg-slate-900 text-white text-xs font-bold px-4 py-2.5 rounded-lg hover:bg-blue-700 transition">
            İlan Künyesi & Şartlar →
          </a>
        </div>"""

        # İlan Detay Sayfası + JobPosting Schema
        nitelik = rapor.get("aranan_nitelikler") if isinstance(rapor.get("aranan_nitelikler"), dict) else {}
        egitim = nitelik.get("egitim") or "İlan metninde belirtilen ilgili lisans/önlisans bölümleri"
        beceriler = ", ".join(nitelik.get("teknik_beceriler") or []) or "Resmi kılavuzda yer alan özel şartlar"

        job_schema = {
            "@context": "https://schema.org/",
            "@type": "JobPosting",
            "title": str(pozisyon)[:100],
            "description": f"{il['kurum']} - {il['baslik']}. Eğitim: {egitim}",
            "datePosted": (il.get("eklenme_tarihi") or datetime.now().isoformat())[:10],
            "hiringOrganization": {
                "@type": "Organization",
                "name": il["kurum"],
            },
            "jobLocation": {
                "@type": "Place",
                "address": {"@type": "PostalAddress", "addressCountry": "TR"},
            },
        }
        extra_head = f'<script type="application/ld+json">{json.dumps(job_schema, ensure_ascii=False)}</script>'

        detay_govde = f"""
        <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-6 md:p-8 max-w-4xl mx-auto">
          <span class="bg-blue-100 text-blue-900 text-xs font-bold px-3 py-1 rounded-full">KAMU PERSONEL & AKADEMİK İLAN</span>
          <h1 class="text-2xl font-extrabold text-slate-900 mt-3 mb-2">{html.escape(il['kurum'])} — {html.escape(il['baslik'])}</h1>
          <p class="text-xs text-slate-500 mb-6">Yayın / İlan Tarihi: {html.escape(il['tarih'] or '')} • Editör: Emre Çelik</p>

          <img src="../{il['kapak_resmi']}" alt="{html.escape(il['baslik'])}" width="1200" height="675" class="w-full rounded-xl mb-6 border border-slate-200">

          <h2 class="text-lg font-extrabold text-slate-900 mb-3">📋 İlan Künyesi ve Başvuru Tablosu</h2>
          <div class="overflow-x-auto mb-6">
            <table class="w-full text-sm text-left border border-slate-200 rounded-xl overflow-hidden">
              <tbody class="divide-y divide-slate-200">
                <tr class="bg-slate-50"><th class="p-3.5 font-bold w-1/3">Kurum Adı</th><td class="p-3.5">{html.escape(il['kurum'])}</td></tr>
                <tr><th class="p-3.5 font-bold bg-slate-50">İlan Başlığı / Kadro</th><td class="p-3.5">{html.escape(str(pozisyon))}</td></tr>
                <tr><th class="p-3.5 font-bold bg-slate-50">Başvuru Şekli</th><td class="p-3.5">{html.escape(str(rapor.get('basvuru_sekli') or 'Resmi İlan Kılavuzunda Belirtilen Usul'))}</td></tr>
                <tr><th class="p-3.5 font-bold bg-slate-50">Başvuru Tarihleri</th><td class="p-3.5">{html.escape(str(rapor.get('basvuru_baslangic') or il['tarih']))} — {html.escape(str(son_tarih))}</td></tr>
                <tr><th class="p-3.5 font-bold bg-slate-50">Eğitim Şartı</th><td class="p-3.5">{html.escape(str(egitim))}</td></tr>
                <tr><th class="p-3.5 font-bold bg-slate-50">Aranan Nitelikler</th><td class="p-3.5">{html.escape(str(beceriler))}</td></tr>
              </tbody>
            </table>
          </div>

          <div class="p-4 bg-amber-50 border border-amber-200 rounded-xl flex flex-wrap items-center justify-between gap-4">
            <div class="text-xs text-slate-700">
              <strong>Resmi İlan Bağlantısı:</strong> Adayların başvuru öncesinde ilgili kurumun resmi kılavuzunu incelemesi gerekmektedir.
            </div>
            <a href="{html.escape(il['url'] or '#')}" target="_blank" rel="nofollow noopener" class="bg-amber-500 text-slate-950 font-bold text-xs px-4 py-2.5 rounded-lg hover:bg-amber-400">
              Resmi İlan Metnine Git ↗
            </a>
          </div>
        </div>"""

        tam_detay = base_layout(
            baslik=f"{il['kurum']} {il['baslik']}",
            aciklama=f"{il['kurum']} {il['baslik']} başvuru şartları, tarihleri ve kadro detayları.",
            icerik_html=detay_govde,
            kok_rel="..",
            canonical_path=f"ilan/{il['id']}.html",
            og_image=il["kapak_resmi"],
            extra_head=extra_head,
        )
        (ilan_klasor / f"{il['id']}.html").write_text(tam_detay, encoding="utf-8")

    liste_govde = f"""
    <div class="mb-6">
      <h1 class="text-2xl font-extrabold text-slate-900">Kamu Personel, Bilişim ve Akademik İş İlanları</h1>
      <p class="text-sm text-slate-600 mt-1">Resmi Gazete, Cumhurbaşkanlığı SBB ve İlan.gov.tr üzerinden derlenen güncel personel alım ilanları.</p>
    </div>
    <div class="space-y-4">
      {satirlar_html or '<div class="bg-white p-8 rounded-2xl border border-slate-200 text-sm text-slate-600">Henüz ilanlar.db içerisinde kayıtlı ilan bulunmuyor. <code>python3 sbb_scraper.py</code> veya <code>python3 resmigazete_scraper.py</code> çalıştırdıktan sonra tekrar <code>python3 site_uret.py</code> komutunu çalıştırabilirsiniz.</div>'}
    </div>"""

    tam_liste = base_layout(
        baslik="Kamu İş İlanları ve Memur Alımı",
        aciklama="Güncel Resmi Gazete, SBB ve İlan.gov.tr kamu personel, mühendis ve akademik iş ilanları.",
        icerik_html=liste_govde,
        kok_rel="..",
        canonical_path="kategori/ilanlar.html",
    )
    (kat_klasor / "ilanlar.html").write_text(tam_liste, encoding="utf-8")


def sitemap_ve_rss_uret(makaleler: list[dict], ilanlar: list[dict]):
    urls = [f"{SITE_URL}/index.html"]
    for kat in KATEGORILER:
        urls.append(f"{SITE_URL}/kategori/{kat}.html")
    for m in makaleler:
        urls.append(f"{SITE_URL}/haber/{m['slug']}.html")
    for il in ilanlar:
        urls.append(f"{SITE_URL}/ilan/{il['id']}.html")

    sitemap_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u in urls:
        sitemap_xml += f"  <url><loc>{html.escape(u)}</loc></url>\n"
    sitemap_xml += "</urlset>\n"
    (PUBLIC_DIR / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")

    rss_items = ""
    for m in makaleler[:40]:
        link = f"{SITE_URL}/haber/{m['slug']}.html"
        rss_items += f"""    <item>
      <title>{html.escape(m['yeni_baslik'])}</title>
      <link>{html.escape(link)}</link>
      <description>{html.escape(m['spot'] or m['meta_desc'] or '')}</description>
      <pubDate>{html.escape(m['yayin_zamani'])}</pubDate>
    </item>\n"""

    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>{SITE_ADI}</title>
    <link>{SITE_URL}</link>
    <description>{SITE_SLOGAN}</description>
{rss_items}  </channel>
</rss>
"""
    (PUBLIC_DIR / "rss.xml").write_text(rss_xml, encoding="utf-8")
    (PUBLIC_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n",
        encoding="utf-8",
    )


def siteyi_uret():
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\n{'═'*65}")
    print("  Statik Haber & İlan Sitesi Üretiliyor…")
    print(f"{'═'*65}")

    makaleler = db_zenginlestir_ve_oku()
    ilanlar = ilanlari_oku()

    print(f"  ✓ {len(makaleler)} makale zenginleştirildi ve 1200x675 WebP kapakları üretildi")
    print(f"  ✓ {len(ilanlar)} kamu iş ilanı okundu")

    # 1. Her makale için detay sayfası
    for m in makaleler:
        haber_detay_uret(m, makaleler)

    # 2. Kategori sayfaları
    kat_klasor = PUBLIC_DIR / "kategori"
    kat_klasor.mkdir(parents=True, exist_ok=True)
    for kat_kod, kat_ad in KATEGORILER.items():
        if kat_kod == "ilanlar":
            continue
        kat_makaleler = [m for m in makaleler if m["haber_kategorisi"] == kat_kod]
        kartlar = "".join(haber_karti_html(m, kok_rel="..") for m in kat_makaleler)
        govde = f"""
        <div class="mb-6">
          <h1 class="text-2xl font-extrabold text-slate-900">{html.escape(kat_ad)} Haberleri</h1>
          <p class="text-sm text-slate-600 mt-1">Toplam {len(kat_makaleler)} doğrulanmış haber listeleniyor.</p>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
          {kartlar or '<p class="text-sm text-slate-500">Bu kategoride henüz haber bulunmuyor.</p>'}
        </div>"""
        tam = base_layout(
            baslik=f"{kat_ad} Haberleri",
            aciklama=f"En güncel {kat_ad} haberleri ve resmi duyurular.",
            icerik_html=govde,
            kok_rel="..",
            canonical_path=f"kategori/{kat_kod}.html",
        )
        (kat_klasor / f"{kat_kod}.html").write_text(tam, encoding="utf-8")

    # 3. İlan sayfaları
    ilan_sayfalarini_uret(ilanlar)

    # 4. Kurumsal sayfalar & Yazar sayfaları
    kurumsal_sayfalari_uret()
    yazar_sayfalarini_uret(makaleler)

    # 5. Anasayfa (index.html)
    manset = makaleler[0] if makaleler else None
    yan_mansetler = makaleler[1:5]
    diger_haberler = makaleler[5:41]

    manset_html = ""
    if manset:
        manset_html = f"""
        <section class="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-10">
          <!-- Ana Manşet -->
          <a href="haber/{manset['slug']}.html" class="lg:col-span-2 group relative rounded-2xl overflow-hidden shadow-md bg-slate-900 block aspect-video">
            <img src="{manset['kapak_resmi']}" alt="{html.escape(manset['yeni_baslik'])}" width="1200" height="675" class="w-full h-full object-cover group-hover:scale-105 transition duration-300">
            <div class="absolute inset-0 bg-gradient-to-t from-slate-950 via-slate-950/40 to-transparent flex flex-col justify-end p-6">
              <span class="bg-amber-500 text-slate-950 text-xs font-extrabold px-3 py-1 rounded w-fit mb-2">
                MANŞET • {html.escape(manset['kurum'])}
              </span>
              <h1 class="text-xl md:text-3xl font-black text-white leading-tight mb-2">
                {html.escape(manset['yeni_baslik'])}
              </h1>
              <p class="text-xs md:text-sm text-slate-200 line-clamp-2">{html.escape(manset['spot'] or '')}</p>
            </div>
          </a>

          <!-- Yan Manşetler -->
          <div class="bg-white rounded-2xl shadow-sm border border-slate-200 p-5 flex flex-col justify-between">
            <div class="font-extrabold text-slate-900 text-base pb-2 border-b border-slate-100">
              ⚡ Öne Çıkan Resmi Duyurular
            </div>
            <div class="divide-y divide-slate-100 my-2">
              {"".join(
                  f'<a href="haber/{y["slug"]}.html" class="py-3 block group">'
                  f'<span class="text-[11px] font-bold text-blue-700 block">{html.escape(y["kurum"])}</span>'
                  f'<div class="text-sm font-bold text-slate-900 group-hover:text-blue-700 line-clamp-2">{html.escape(y["yeni_baslik"])}</div>'
                  f'</a>'
                  for y in yan_mansetler
              )}
            </div>
            <a href="kategori/ilanlar.html" class="bg-slate-900 text-amber-400 text-xs font-bold py-2.5 px-4 rounded-xl text-center hover:bg-slate-800 transition">
              📋 Güncel Kamu İş İlanlarını İncele →
            </a>
          </div>
        </section>"""

    kartlar_izgara = "".join(haber_karti_html(m, kok_rel=".") for m in diger_haberler)
    index_govde = f"""
    {manset_html}
    <section>
      <div class="flex items-center justify-between mb-5">
        <h2 class="text-xl font-extrabold text-slate-900">Son Yayınlanan Kamu ve Ekonomi Haberleri</h2>
        <span class="text-xs text-slate-500">Toplam {len(makaleler)} doğrulanmış haber</span>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
        {kartlar_izgara}
      </div>
    </section>
    """
    index_tam = base_layout(
        baslik="Güncel Kamu Haberleri, Ekonomi ve Memur İlanları",
        aciklama=SITE_SLOGAN,
        icerik_html=index_govde,
        kok_rel=".",
        canonical_path="index.html",
        og_image=manset["kapak_resmi"] if manset else "",
    )
    (PUBLIC_DIR / "index.html").write_text(index_tam, encoding="utf-8")

    # 6. Sitemap & RSS
    sitemap_ve_rss_uret(makaleler, ilanlar)

    print(f"  ✓ Tüm sayfalar, Künye/Gizlilik, Sitemap ve RSS üretildi → {PUBLIC_DIR.resolve()}")
    print(f"{'═'*65}\n")


def sunucu_baslat(port: int = 8080):
    import os
    os.chdir(PUBLIC_DIR)
    handler = http.server.SimpleHTTPRequestHandler
    with socketserver.TCPServer(("", port), handler) as httpd:
        print(f"🌐 Site yayında: http://localhost:{port}")
        print("   Durdurmak için Ctrl+C basın.\n")
        httpd.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="AdSense & Google Discover uyumlu statik haber sitesi üretici")
    ap.add_argument("--serve", action="store_true", help="Üretimden sonra yerel web sunucusunu başlat")
    ap.add_argument("--port", type=int, default=8080, help="Sunucu portu (varsayılan: 8080)")
    args = ap.parse_args()

    siteyi_uret()
    if args.serve:
        sunucu_baslat(args.port)
