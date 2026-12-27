"""
DeepSeek ile haber yeniden yazma motoru.
DB'deki işlenmemiş haberleri alır → Türk haber sitesi formatında yeniden yazar
→ yeniden_yazilmis tablosuna + JSON export'a kaydeder.
"""

import sqlite3
import json
import os
import time
import logging
import re
import requests
import urllib3
from datetime import datetime
from pathlib import Path

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

DB_PATH  = Path("haberler.db")
JSON_DIR = Path("json_export")
LOG_FILE = Path("yeniden_yaz.log")

DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL   = "deepseek-chat"

# .env dosyasından veya ortam değişkeninden oku
def _load_env():
    env_file = Path(".env")
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())

_load_env()
API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")


def _setup_logger(name: str, log_file: Path) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
        logger.propagate = False
    return logger


log = _setup_logger("yeniden_yaz", LOG_FILE)

# ── DB ────────────────────────────────────────────────────────────────────────

def init_yeniden_yaz_tablosu(conn: sqlite3.Connection):
    # haberler tablosunda editoryal_durum kolonu yoksa ekle
    cols = {r[1] for r in conn.execute("PRAGMA table_info(haberler)")}
    if cols and "editoryal_durum" not in cols:
        conn.execute("ALTER TABLE haberler ADD COLUMN editoryal_durum TEXT")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS yeniden_yazilmis (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            haber_id         INTEGER UNIQUE REFERENCES haberler(id),
            kurum            TEXT NOT NULL,
            kaynak_kategori  TEXT NOT NULL,
            haber_kategorisi TEXT,

            orijinal_baslik  TEXT NOT NULL,
            orijinal_link    TEXT,

            yeni_baslik      TEXT NOT NULL,
            alt_baslik       TEXT,
            spot             TEXT,
            icerik           TEXT NOT NULL,
            meta_desc        TEXT,
            anahtar_kelimeler TEXT,
            slug             TEXT,
            resimler         TEXT,
            ozet_maddeler    TEXT,
            sss              TEXT,
            kapak_resmi      TEXT,
            yayin_zamani     TEXT,

            yazilma_zamani   TEXT NOT NULL,
            model            TEXT NOT NULL
        )
    """)
    yw_cols = {r[1] for r in conn.execute("PRAGMA table_info(yeniden_yazilmis)")}
    for yeni_kolon in (
        "kaynak_kategori",
        "haber_kategorisi",
        "resimler",
        "ozet_maddeler",
        "sss",
        "kapak_resmi",
        "yayin_zamani",
    ):
        if yeni_kolon not in yw_cols:
            conn.execute(f"ALTER TABLE yeniden_yazilmis ADD COLUMN {yeni_kolon} TEXT")

    if "kategori" in yw_cols:
        conn.execute("""
            UPDATE yeniden_yazilmis
            SET haber_kategorisi = COALESCE(haber_kategorisi, kategori, 'gundem'),
                kaynak_kategori  = COALESCE(kaynak_kategori, 'kurum')
            WHERE haber_kategorisi IS NULL OR kaynak_kategori IS NULL
        """)

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yw_haber_id ON yeniden_yazilmis(haber_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_yw_kurum ON yeniden_yazilmis(kurum)"
    )
    if cols:
        conn.execute("""
            UPDATE haberler
            SET editoryal_durum = 'yazildi'
            WHERE editoryal_durum IS NULL
              AND id IN (SELECT haber_id FROM yeniden_yazilmis WHERE haber_id IS NOT NULL)
        """)
    conn.commit()


def islenmemis_haberler(
    conn: sqlite3.Connection,
    limit: int = 50,
    editoryal_filtre: bool = False,
) -> list[dict]:
    """yeniden_yazilmis'te olmayan (ve editoryal_filtre=True ise elenmemiş) haberler."""
    ek_kosul = "AND (h.editoryal_durum IS NULL OR h.editoryal_durum != 'elendi')" if editoryal_filtre else ""
    rows = conn.execute(f"""
        SELECT h.id, h.kurum, h.kategori, h.baslik, h.link, h.tarih, h.ozet
        FROM haberler h
        LEFT JOIN yeniden_yazilmis y ON h.id = y.haber_id
        WHERE y.id IS NULL {ek_kosul}
        ORDER BY h.ilk_gorulme DESC
        LIMIT ?
    """, (limit,)).fetchall()
    cols = ["id", "kurum", "kategori", "baslik", "link", "tarih", "ozet"]
    return [dict(zip(cols, r)) for r in rows]


def kaydet_yeniden_yazilmis(conn: sqlite3.Connection, kayit: dict):
    kayit.setdefault("ozet_maddeler", "[]")
    kayit.setdefault("sss", "[]")
    kayit.setdefault("kapak_resmi", "")
    kayit.setdefault("yayin_zamani", kayit.get("yazilma_zamani", ""))
    kayit.setdefault("kategori", kayit.get("haber_kategorisi") or kayit.get("kaynak_kategori") or "gundem")
    yw_cols = {r[1] for r in conn.execute("PRAGMA table_info(yeniden_yazilmis)")}
    ek_kolon = ", kategori" if "kategori" in yw_cols else ""
    ek_deger = ", :kategori" if "kategori" in yw_cols else ""
    try:
        conn.execute(f"""
            INSERT INTO yeniden_yazilmis
            (haber_id, kurum, kaynak_kategori, haber_kategorisi{ek_kolon},
             orijinal_baslik, orijinal_link,
             yeni_baslik, alt_baslik, spot, icerik, meta_desc,
             anahtar_kelimeler, slug, resimler,
             ozet_maddeler, sss, kapak_resmi, yayin_zamani,
             yazilma_zamani, model)
            VALUES
            (:haber_id, :kurum, :kaynak_kategori, :haber_kategorisi{ek_deger},
             :orijinal_baslik, :orijinal_link,
             :yeni_baslik, :alt_baslik, :spot, :icerik, :meta_desc,
             :anahtar_kelimeler, :slug, :resimler,
             :ozet_maddeler, :sss, :kapak_resmi, :yayin_zamani,
             :yazilma_zamani, :model)
        """, kayit)
        conn.execute(
            "UPDATE haberler SET editoryal_durum = 'yazildi' WHERE id = ?",
            (kayit["haber_id"],),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        pass  # zaten yazılmış


# ── DEEPSEEK ──────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """Sen 15 yıllık deneyimli bir Türk haber muhabirisin. Sabah gazetesinde saha muhabirliği, \
Hürriyet'te editörlük yaptın. Sana gelen kuru kuruya ham haber verisini, gerçek bir gazetecinin \
kalemiyle, okuyucunun ekranda okumaktan zevk alacağı, insan sesi taşıyan bir habere dönüştüreceksin.

━━━ KURAL 1: TANITIM DİLİNİ TAMAMEN TERK ET ━━━
Ham haber genellikle belediye veya devlet kurumunun kendi yayınladığı metinden geliyor.
Bu metinler PR (halkla ilişkiler) diliyle yazılmış olabilir. SEN BİR GAZETECİSİN, PR yazarı değil.

YASAK ifadeler ve alternatifler:
✗ "Başarıyla hayata geçirildi"         → ✓ "uygulamaya konuldu" / "başladı"
✗ "Vatandaşlarımıza sunulan hizmet"    → ✓ "hizmet" / "uygulama"
✗ "Önemli bir adım atıldı"             → ✓ ne olduğunu yaz, önemini sen söyleme
✗ "Değerli hemşehrilerimiz"            → ✓ "sakinler" / "kent halkı" / isimsiz bırak
✗ "Güzel şehrimiz / güzel ilçemiz"     → ✓ sadece yer adını yaz
✗ "Verimli bir toplantı gerçekleşti"   → ✓ toplantıda ne kararlaştırıldığını yaz
✗ "Katkılarından dolayı teşekkür"      → ✓ bu cümleyi at
✗ "Misyonumuz / vizyonumuz"            → ✓ bu cümleyi at

━━━ KURAL 2: HABERİ UZAT — GAZETE HABERİ OLARAK YAZ ━━━
İçerik (icerik alanı) en az 600 kelime OLMAK ZORUNDA. Kısa bilgiyi uzatmanın yolları:
- Konuya bağlam ekle: bu karar/proje neden gündeme geldi? Daha önce ne vardı?
- Rakam ve detay ver: kaç kişiyi etkiliyor? Ne zamandan beri devam ediyor?
- Karşılaştır: benzer uygulamalar başka şehirlerde var mı?
- Vatandaş perspektifi ekle: bu durum günlük hayatı nasıl etkiler? (uydurmadan, mantıksal çıkarım yap)
- Süreç anlat: bu noktaya nasıl gelindi? Bundan sonra ne olacak?
Ham bilgi az olsa bile bu tekniklerle metni derinleştir. Uydurmadan zenginleştir.

━━━ KURAL 3: İNSAN SESİ KULLAN ━━━
Resmi dil değil, gazeteci dili. Okuyucu sabah kahvesiyle okuyormuş gibi:
- Cümleleri çeşitlendir: kısa-sert + uzun-açıklayıcı
- Zaman zaman doğrudan hitap: "Peki bu ne anlama geliyor?" / "Rakamlar çarpıcı:"
- Geçiş cümleleri kullan: "Ancak / Bununla birlikte / Öte yandan / Dikkat çeken nokta şu:"
- Paragraf sonlarını merak uyandıracak şekilde bitir (bir sonrakini okuttur)

━━━ KURAL 4: GERÇEKLİĞE BAĞLILIK (taviz yok) ━━━
- Ham haberde OLMAYAN rakam, isim, tarih, alıntı UYDURMA. Asla.
- Eksik bilgiyi "bilinmiyor", "açıklanmadı" diye geç, uydurma.
- Var olan bilgiyi bağlamla zenginleştir, yeni bilgi üretme.

━━━ KURAL 5: YAPISAL STANDARTLAR ━━━
Paragraf düzeni (ters piramit):
  P1 — Ana olay: kim, ne yaptı, ne zaman, nerede (spot'u tekrarlama, geliştir)
  P2 — En kritik detay veya rakam
  P3 — Nasıl / neden / süreç
  P4 — Bağlam ve arka plan
  P5 — Etkisi / sonucu / bundan sonra ne olacak
  P6 — (varsa) Kaynak, alıntı veya ek bilgi

HTML formatı: paragrafları <p> etiketiyle sar. Önemli rakam/kelimeleri <strong> ile vurgula.
Alt başlık kullanmak istersen <h3> kullan (zorunlu değil, uzun metinde yardımcı olur).

━━━ KATEGORİ TONU ━━━
- EKONOMİ: Rakam ve kaynak önce. Terimleri doğru yaz (TÜFE, faiz, dolar/TL).
- ASAYİŞ: Olay akışı hızlı, kişiler baş harfle (M.B. gibi), yaş parantezle.
- GÜNDEM: Tarafsız; "iddia etti / açıkladı / savundu" ile atıf yap.
- SPOR: Enerjik, skor/dakika doğruluğu kritik.

━━━ ÇIKTI ALANLARI ━━━
yeni_baslik : 8-12 kelime, dikkat çekici ama yanıltıcı değil
alt_baslik  : başlıkta olmayan yeni 1 bilgi, 15-20 kelime
spot        : 2-3 cümle, 5N1K, en kritik bilgi önce
ozet_maddeler : Haberin en önemli 3 noktasını özetleyen 3 kısa cümlelik liste ("3 Maddede Haberin Özeti" kutusu için)
icerik      : MİN 600 KELIME, HTML <p> etiketli paragraflar, ters piramit yapısı
sss         : Okuyucunun Google'da arayabileceği 3 adet Sıkça Sorulan Soru ve net cevabı (FAQ Schema için)
meta_desc   : TAM OLARAK 150-160 karakter (daha uzun yazarsan kesilir, kısa yazarsan SEO zarar görür)
anahtar_kelimeler : 5-7 kelime, virgülle ayrılmış
slug        : max 60 karakter, küçük harf, tire, Türkçe karakter yok
              (ç→c, ş→s, ğ→g, ı→i, ö→o, ü→u, boşluk→tire)

━━━ ÇIKTI FORMATI ━━━
SADECE JSON döndür. Markdown bloğu, açıklama, ek metin YOK.
Çift tırnakları \\", satır sonlarını \\n ile escape et.

{
  "kategori": "gundem|ekonomi|asayis|spor|magazin|teknoloji|dunya",
  "yeni_baslik": "...",
  "alt_baslik": "...",
  "spot": "...",
  "ozet_maddeler": [
    "1. kritik özet maddesi",
    "2. kritik özet maddesi",
    "3. kritik özet maddesi"
  ],
  "icerik": "<p>paragraf1</p>\\n<p>paragraf2</p>\\n...",
  "sss": [
    {"soru": "Konuyla ilgili en çok merak edilen soru 1?", "cevap": "Net ve doyurucu cevap 1."},
    {"soru": "Konuyla ilgili merak edilen soru 2?", "cevap": "Net ve doyurucu cevap 2."},
    {"soru": "Konuyla ilgili merak edilen soru 3?", "cevap": "Net ve doyurucu cevap 3."}
  ],
  "meta_desc": "...",
  "anahtar_kelimeler": "kelime1, kelime2, kelime3",
  "slug": "slug-buraya"
}

Son <p> paragrafının içine "Kaynak: [KURUM_ADI]" ekle."""


def deepseek_yeniden_yaz(haber: dict, retry: int = 2) -> dict | None:
    if not API_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY bulunamadı. .env dosyasını kontrol et.")

    # Sayfa içeriği: dışarıdan enjekte edildiyse kullan, yoksa çek
    link = haber.get("link") or ""
    if "_sayfa_metni" in haber:
        tam_metin = haber["_sayfa_metni"]
        resimler  = haber.get("_resimler", [])
    else:
        sayfa     = haber_sayfasi_cek(link) if link else {"metin": "", "resimler": []}
        tam_metin = sayfa["metin"]
        resimler  = sayfa["resimler"]

    # Veri zenginliğini belirle
    if len(tam_metin.split()) > 80:
        bilgi_seviyesi = "TAM SAYFA"
    elif len((haber.get("ozet") or "").split()) > 15:
        bilgi_seviyesi = "ÖZET VAR"
    else:
        bilgi_seviyesi = "KISITLI"

    resim_blogu = ""
    if resimler:
        resim_blogu = "\nSAYFA RESİMLERİ:\n" + "\n".join(f"  - {u}" for u in resimler)

    user_msg = (
        f"KURUM: {haber['kurum']}\n"
        f"KAYNAK KATEGORİ: {haber['kategori']}\n"
        f"ORİJİNAL BAŞLIK: {haber['baslik']}\n"
        f"TARİH: {haber.get('tarih') or 'bilinmiyor'}\n"
        f"KAYNAK LİNK: {link or 'yok'}\n"
        f"VERİ SEVİYESİ: {bilgi_seviyesi}\n"
        + resim_blogu
        + "\n\nHABER SAYFA İÇERİĞİ:\n"
        + (tam_metin if tam_metin else haber.get("ozet") or "(içerik yok — sadece başlıktan yaz)")
        + "\n\nBu haberi Türk haber sitesi formatında yeniden yaz."
        + (
            "\n\nNOT — Veri KISITLI: Asılsız rakam/detay üretme; "
            "bağlam ve arka planla derinleştir."
            if bilgi_seviyesi == "KISITLI" else ""
        )
    )

    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": user_msg},
        ],
        "temperature": 0.75,
        "max_tokens": 3500,
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type":  "application/json",
    }

    for deneme in range(retry + 1):
        try:
            r = requests.post(
                DEEPSEEK_API_URL, json=payload, headers=headers, timeout=60
            )
            r.raise_for_status()
            raw = r.json()["choices"][0]["message"]["content"]
            return json.loads(raw)
        except (requests.RequestException, KeyError, json.JSONDecodeError) as e:
            log.warning(f"DeepSeek hata (deneme {deneme+1}): {e}")
            if deneme < retry:
                time.sleep(3)

    return None


# ── HABER SAYFASI İÇERİK ÇEKME ───────────────────────────────────────────────

_SCRAPE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9",
}

# Makale gövdesi için denenecek CSS seçiciler (öncelik sırasıyla)
_ICERIK_SELECTORS = [
    "article .haber-detay-icerik",
    "article .news-detail-content",
    ".haber-detay .icerik",
    ".haber-icerik",
    ".news-content",
    ".news-detail",
    ".haber-detay",
    ".icerik-alani",
    ".article-body",
    ".entry-content",
    ".post-content",
    ".detay-icerik",
    "article",
    ".habericerik",
    ".haberDetay",
    "#haberIcerik",
    "#newsContent",
    ".news-text",
    ".content-body",
]

# Sayfadan çıkarılacak gürültü elementleri
_TEMIZLE_SELECTORS = [
    "nav", "header", "footer", ".reklam", ".reklam-alani",
    ".sidebar", ".side-bar", ".related", ".ilgili-haberler",
    ".social", ".share", ".paylas", ".yorum", ".comments",
    "script", "style", "noscript", ".breadcrumb",
    ".tags", ".etiketler", ".pagination",
]

# Haber görseli olmayan URL örüntüleri (logo, ikon, banner, tracker)
_KOTU_RESIM_RE = re.compile(
    r"(logo|icon|banner|sprite|pixel|avatar|placeholder"
    r"|loading|spinner|arrow|button|bg-|background"
    r"|\.gif$|1x1|tracking|analytics)",
    re.IGNORECASE,
)


def haber_sayfasi_cek(url: str) -> dict:
    """
    Haber detay sayfasından tam metin ve resim URL'lerini çeker.
    Döner: {"metin": str, "resimler": list[str], "basarili": bool}
    """
    bos = {"metin": "", "resimler": [], "basarili": False}
    if not url:
        return bos

    try:
        try:
            r = requests.get(url, headers=_SCRAPE_HEADERS, timeout=15)
        except requests.exceptions.SSLError:
            r = requests.get(url, headers=_SCRAPE_HEADERS, timeout=15, verify=False)
        r.raise_for_status()
        try:
            html_text = r.content.decode("utf-8")
        except UnicodeDecodeError:
            html_text = r.content.decode(r.apparent_encoding or "windows-1254", errors="replace")
    except requests.RequestException as e:
        log.warning(f"Haber sayfası çekilemedi {url}: {e}")
        return bos

    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html_text, "html.parser")

    # Gürültü elementlerini kaldır
    for sel in _TEMIZLE_SELECTORS:
        for el in soup.select(sel):
            el.decompose()

    # Makale gövdesini bul
    govde = None
    for sel in _ICERIK_SELECTORS:
        govde = soup.select_one(sel)
        if govde and len(govde.get_text(strip=True)) > 100:
            log.debug(f"Makale gövdesi bulundu: '{sel}' — {url}")
            break

    # Hiçbiri tutmadıysa <main> veya <body> dene
    if not govde:
        govde = soup.find("main") or soup.find("body")

    if not govde:
        return bos

    # ── Metin çıkar ──────────────────────────────────────────────────────────
    paragraflar = []
    for tag in govde.find_all(["p", "h2", "h3", "h4", "li", "blockquote"]):
        metin = tag.get_text(separator=" ", strip=True)
        if len(metin) > 25:  # tek kelimelik artıkları at
            paragraflar.append(metin)

    tam_metin = "\n\n".join(paragraflar)

    # ── Resimleri çıkar ──────────────────────────────────────────────────────
    from urllib.parse import urljoin
    resimler = []
    gorulmus = set()

    for img in govde.find_all("img"):
        # src veya data-src (lazy load)
        src = (
            img.get("src") or
            img.get("data-src") or
            img.get("data-lazy-src") or
            img.get("data-original")
        )
        if not src:
            continue

        full_url = urljoin(url, src)

        # Küçük resimler ve gürültüyü filtrele
        if _KOTU_RESIM_RE.search(full_url):
            continue
        if full_url in gorulmus:
            continue

        # Boyut filtresi (varsa)
        w = img.get("width") or img.get("data-width") or ""
        h = img.get("height") or img.get("data-height") or ""
        try:
            if int(str(w)) < 100 or int(str(h)) < 100:
                continue
        except (ValueError, TypeError):
            pass  # boyut bilgisi yoksa geç

        gorulmus.add(full_url)
        resimler.append(full_url)

    log.info(
        f"Sayfa çekildi: {url} — "
        f"{len(tam_metin.split())} kelime, {len(resimler)} resim"
    )
    return {"metin": tam_metin[:8000], "resimler": resimler[:10], "basarili": True}


_TR_MAP = str.maketrans("çğışöüÇĞİŞÖÜ", "cgisouCGISOu")

def slug_yap(metin: str, max_len: int = 60) -> str:
    """Türkçe metni URL-safe slug'a çevirir."""
    s = metin.lower().translate(_TR_MAP)
    s = re.sub(r"[^a-z0-9\s\-]", "", s)
    s = re.sub(r"[\s\-]+", "-", s).strip("-")
    return s[:max_len]


# ── JSON EXPORT ───────────────────────────────────────────────────────────────

def json_export_yeniden(conn: sqlite3.Connection):
    JSON_DIR.mkdir(exist_ok=True)
    rows = conn.execute("""
        SELECT kurum, kaynak_kategori, haber_kategorisi,
               yeni_baslik, alt_baslik, spot,
               icerik, meta_desc, anahtar_kelimeler, slug,
               resimler, ozet_maddeler, sss, kapak_resmi, yayin_zamani,
               orijinal_link, orijinal_baslik, yazilma_zamani
        FROM yeniden_yazilmis
        ORDER BY COALESCE(yayin_zamani, yazilma_zamani) DESC
    """).fetchall()
    cols = [
        "kurum", "kaynak_kategori", "haber_kategorisi",
        "yeni_baslik", "alt_baslik", "spot",
        "icerik", "meta_desc", "anahtar_kelimeler", "slug",
        "resimler", "ozet_maddeler", "sss", "kapak_resmi", "yayin_zamani",
        "orijinal_link", "orijinal_baslik", "yazilma_zamani",
    ]
    data = []
    for r in rows:
        kayit = dict(zip(cols, r))
        for json_alan in ("resimler", "ozet_maddeler", "sss"):
            try:
                kayit[json_alan] = json.loads(kayit.get(json_alan) or "[]")
            except (json.JSONDecodeError, TypeError):
                kayit[json_alan] = []
        data.append(kayit)
    out  = JSON_DIR / "yeniden_yazilmis.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"Export: {out} ({len(data)} makale)")
    return out


# ── ANA DÖNGÜ ─────────────────────────────────────────────────────────────────

def calistir(
    limit: int = 20,
    kategori: str | None = None,
    kurum: str | None = None,
    delay: float = 1.5,
):
    if not API_KEY:
        print("\n[HATA] .env dosyasına DEEPSEEK_API_KEY ekle.\n")
        print("  echo 'DEEPSEEK_API_KEY=sk-xxx' > .env\n")
        return

    conn = sqlite3.connect(DB_PATH)
    init_yeniden_yaz_tablosu(conn)

    bekleyenler = islenmemis_haberler(conn, limit=limit * 3)  # filtre için fazla al

    if kategori:
        bekleyenler = [h for h in bekleyenler if h["kategori"] == kategori]
    if kurum:
        bekleyenler = [h for h in bekleyenler if kurum.lower() in h["kurum"].lower()]

    bekleyenler = bekleyenler[:limit]

    if not bekleyenler:
        print("İşlenecek yeni haber yok.")
        conn.close()
        return

    print(f"\n{'═'*65}")
    print(f"  DeepSeek Haber Yeniden Yazma — {datetime.now().strftime('%d.%m.%Y %H:%M')}")
    print(f"  {len(bekleyenler)} haber işlenecek  |  model: {DEEPSEEK_MODEL}")
    print(f"{'═'*65}\n")

    basarili = 0
    hatali   = 0

    for i, haber in enumerate(bekleyenler, 1):
        print(f"  [{i:>3}/{len(bekleyenler)}] {haber['kurum'][:25]:<25} {haber['baslik'][:45]}…")

        # Sayfa içeriğini çek (resimler için kaydet)
        link  = haber.get("link") or ""
        sayfa = haber_sayfasi_cek(link) if link else {"metin": "", "resimler": [], "basarili": False}
        resim_str = json.dumps(sayfa["resimler"], ensure_ascii=False) if sayfa["resimler"] else "[]"

        if sayfa["basarili"]:
            print(f"         → sayfa çekildi: {len(sayfa['metin'].split())} kelime, {len(sayfa['resimler'])} resim")

        # deepseek_yeniden_yaz zaten içeride sayfa çekiyor — ama burada çektiğimiz
        # resim listesini kayıt için saklıyoruz. İçerik çekmeyi tekrar etmemek için
        # haber'e sayfa metnini enjekte et
        haber_zengin = {**haber, "_sayfa_metni": sayfa["metin"], "_resimler": sayfa["resimler"]}
        sonuc = deepseek_yeniden_yaz(haber_zengin)

        if not sonuc:
            print(f"         ✗ DeepSeek yanıt vermedi, atlanıyor")
            hatali += 1
            time.sleep(delay)
            continue

        slug = slug_yap(sonuc.get("slug") or sonuc.get("yeni_baslik") or haber["baslik"])
        simdi = datetime.now()
        # Zamana yayılı yayın saati (her haber arası 18 dk fark)
        from datetime import timedelta
        yayin_dt = simdi + timedelta(minutes=(i - 1) * 18)

        kayit = {
            "haber_id":          haber["id"],
            "kurum":             haber["kurum"],
            "kaynak_kategori":   haber["kategori"],
            "haber_kategorisi":  sonuc.get("kategori", ""),
            "orijinal_baslik":   haber["baslik"],
            "orijinal_link":     link,
            "yeni_baslik":       sonuc.get("yeni_baslik", haber["baslik"]),
            "alt_baslik":        sonuc.get("alt_baslik", ""),
            "spot":              sonuc.get("spot", ""),
            "icerik":            sonuc.get("icerik", ""),
            "meta_desc":         sonuc.get("meta_desc", "")[:160],
            "anahtar_kelimeler": sonuc.get("anahtar_kelimeler", ""),
            "slug":              slug,
            "resimler":          resim_str,
            "ozet_maddeler":     json.dumps(sonuc.get("ozet_maddeler") or [], ensure_ascii=False),
            "sss":               json.dumps(sonuc.get("sss") or [], ensure_ascii=False),
            "kapak_resmi":       f"img/kapak/{slug}.webp",
            "yayin_zamani":      yayin_dt.isoformat(),
            "yazilma_zamani":    simdi.isoformat(),
            "model":             DEEPSEEK_MODEL,
        }

        kaydet_yeniden_yazilmis(conn, kayit)
        basarili += 1
        print(f"         ✓ → {kayit['yeni_baslik'][:55]}")
        time.sleep(delay)

    out = json_export_yeniden(conn)
    conn.close()

    print(f"\n{'═'*65}")
    print(f"  Başarılı : {basarili}")
    print(f"  Hatalı   : {hatali}")
    print(f"  Export   : {out.resolve()}")
    print(f"{'═'*65}\n")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="DeepSeek haber yeniden yazma")
    ap.add_argument("--limit",    type=int, default=20,  help="Max haber sayısı (varsayılan: 20)")
    ap.add_argument("--kat",      type=str, default=None, help="Kategori filtresi: belediye|bakanlık|kurum")
    ap.add_argument("--kurum",    type=str, default=None, help="Kurum adı filtresi")
    ap.add_argument("--delay",    type=float, default=1.5, help="İstekler arası bekleme (sn)")
    args = ap.parse_args()

    calistir(
        limit=args.limit,
        kategori=args.kat,
        kurum=args.kurum,
        delay=args.delay,
    )
