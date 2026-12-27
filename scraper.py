"""
Türkiye kamu kurumları haber takip sistemi.
81 belediye + 17 bakanlık + Cumhurbaşkanlığı/TBMM + devlet kurumları.
"""

import sqlite3
import json
import hashlib
import logging
import time
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import urllib3
from bs4 import BeautifulSoup

from belediyeler import TUM_KURUMLAR

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

DB_PATH  = Path("haberler.db")
JSON_DIR = Path("json_export")
LOG_FILE = Path("scraper.log")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}
TIMEOUT = 15
DELAY   = 2

KATEGORI_ETIKET = {
    "belediye":         "Belediye",
    "bakanlık":         "Bakanlık",
    "cumhurbaskanligi": "Cumhurbaşk./TBMM",
    "kurum":            "Devlet Kurumu",
}

# Türkçe ay adları — tarihleri tespit için
TR_AYLAR = (
    "ocak|şubat|mart|nisan|mayıs|haziran|"
    "temmuz|ağustos|eylül|ekim|kasım|aralık"
)
TARIH_RE = re.compile(
    rf"\d{{1,2}}\s*({TR_AYLAR})\s*\d{{4}}"
    r"|\d{2}[./]\d{2}[./]\d{4}"
    r"|\d{4}-\d{2}-\d{2}",
    re.IGNORECASE,
)

# Navigasyon/çöp URL örüntüleri — bunları haber sayma
KOTU_URL_RE = re.compile(
    r"^(mailto:|tel:|javascript:|#)"
    r"|/(anasayfa|login|kullanici|dashboard|giris|baskan-ozgecmis"
    r"|baskanin-gorevleri|baskana-mesaj|vizyonumuz|kurumsal-yapi"
    r"|meclis-uyeleri|meclis-gundemi|faaliyet-rapor|gelir-gider"
    r"|stratejik-plan|ic-kontrol|eski-baskanlar|raporlar|yayinlar"
    r"|ozgecmis|hakkimizda|iletisim|harita|sitemap|404|search"
    r"|kvkk|gizlilik|cerez)[^/]*$",
    re.IGNORECASE,
)

# Navigasyon başlıkları
KOTU_BASLIK_RE = re.compile(
    r"^(anasayfa|kurumsal|başkan|hakkımızda|iletişim|haberler$"
    r"|duyurular$|projeler$|hizmetler$|meclis|bütçe|raporlar?$"
    r"|yayınlar?$|galeri$|video$|fotoğraf$|arama$|giris$"
    r"|kvkk|gizlilik|\{\{|\}\}|@|\+\d"
    r"|haber\s+detay[ıi]$|detaylar[ıi]\s+incele$|genel\s+duyurular"
    r"|karekod\s+duyurular[ıi]|gelir\s+tarifesi|tarifeler\s+ve\s+abone"
    r"|eğitim\s+ve\s+kültür\s+merkezleri|görev\s+ve\s+yetkileri"
    r"|whatsapp\s+iletişim|misyon\s*/?\s*vizyon|vizyon\s*/?\s*misyon"
    r"|teşkilat\s+şemas[ıi]|erişilebilirlik\s+özellikleri"
    r"|basın\s+ve\s+halkla\s+ilişkiler|tanıtım\s+ve\s+basın\s+odası"
    r"|video\s+galeri|foto\s+galeri|mevzuat\s+el\s+kitabı"
    r"|emniyet\s+genel\s+müdürlerimiz|dilekçe\s+hakkında"
    r"|emeklilik\s+hizmetleri\s+genel\s+müdürlüğü"
    r"|sigorta\s+primleri\s+genel\s+müdürlüğü"
    r"|rtük\s+etkinlikleri$|medya\s+ve\s+kadın$"
    r"|\d{4}\s+(bültenleri|meclis\s+kararları)$)",
    re.IGNORECASE,
)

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


log = _setup_logger("scraper", LOG_FILE)


# ── DB ────────────────────────────────────────────────────────────────────────

def init_db(conn: sqlite3.Connection):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(haberler)")}
    if cols and "kurum" not in cols:
        log.warning("Eski şema — yeniden oluşturuluyor.")
        conn.execute("DROP TABLE haberler")
        conn.commit()
        cols = set()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS haberler (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            kurum           TEXT NOT NULL,
            kategori        TEXT NOT NULL,
            baslik          TEXT NOT NULL,
            link            TEXT,
            tarih           TEXT,
            ozet            TEXT,
            hash            TEXT UNIQUE,
            ilk_gorulme     TEXT NOT NULL,
            editoryal_durum TEXT
        )
    """)
    if cols and "editoryal_durum" not in cols:
        conn.execute("ALTER TABLE haberler ADD COLUMN editoryal_durum TEXT")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_kurum    ON haberler(kurum)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_kategori ON haberler(kategori)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hash     ON haberler(hash)")
    conn.commit()


def temizle_cop(conn: sqlite3.Connection) -> int:
    """DB'deki navigasyon/çöp kayıtları sil (yeniden_yazilmis'te olmayanlar)."""
    r = conn.execute("""
        DELETE FROM haberler WHERE
            editoryal_durum IS NOT 'yazildi' AND (
                link IS NULL OR
                link GLOB 'mailto:*' OR link GLOB 'tel:*' OR
                link LIKE '%.rar' OR link LIKE '%.pdf' OR link LIKE '%.zip' OR
                length(baslik) < 12 OR length(baslik) > 300 OR
                baslik GLOB '{{*' OR baslik LIKE '%@%' OR
                baslik GLOB '[0-9][0-9][0-9][0-9][0-9]*' OR
                baslik LIKE 'Anasayfa%' OR baslik LIKE '%Giriş Yap%' OR
                baslik LIKE '%Hesabım%' OR baslik LIKE 'Kurumsal%' OR
                baslik LIKE 'Genel Sekreterlik%' OR baslik LIKE 'Meclis Üyeler%' OR
                baslik LIKE 'Vizyon%' OR baslik LIKE 'Misyon%' OR
                baslik LIKE 'Belediye Tarih%' OR baslik LIKE 'İlçe Beled%' OR
                baslik LIKE 'Haber Detay%' OR baslik LIKE 'Detayları İncele%' OR
                baslik LIKE 'Görev ve Yetkiler%' OR baslik LIKE 'WhatsApp İletişim%' OR
                baslik LIKE 'Teşkilat Şeması%' OR baslik LIKE 'Erişilebilirlik Özellik%' OR
                baslik LIKE 'Basın ve Halkla İlişkiler%' OR baslik LIKE 'Tanıtım ve Basın%' OR
                baslik LIKE 'Video Galeri%' OR baslik LIKE 'Mevzuat El Kitabı%' OR
                baslik LIKE 'Emniyet Genel Müdürlerimiz%' OR baslik LIKE 'Dilekçe Hakkında%' OR
                baslik LIKE 'Gelir Tarifesi%' OR baslik LIKE 'Tarifeler ve Abone%' OR
                baslik LIKE 'Eğitim ve Kültür Merkezleri%' OR
                link LIKE '%/hizmetler/%' OR link LIKE '%/kurumsal/%' OR
                link LIKE '%/projeler/%' OR link LIKE '%/galeri/%' OR
                link LIKE '%/meclis/%' OR link LIKE '%/birimler/%' OR
                link LIKE '%/iletisim%' OR link LIKE '%/harita%' OR
                link LIKE '%/kullanici%' OR link LIKE '%/dashboard%' OR
                link LIKE '%/login%' OR link LIKE '%/giris%' OR
                (link NOT LIKE '%/haber%'
                 AND link NOT LIKE '%/duyuru%'
                 AND link NOT LIKE '%/basin%'
                 AND link NOT LIKE '%/icerik%'
                 AND link NOT LIKE '%/detay%'
                 AND link NOT LIKE '%/news%'
                 AND link NOT LIKE '%/gundem%'
                 AND link NOT LIKE '%/makale%'
                 AND link NOT GLOB '*[0-9][0-9][0-9][0-9][0-9]*'
                )
            )
    """)
    conn.commit()
    return r.rowcount


def haber_hash(kurum: str, baslik: str, link: str) -> str:
    raw = f"{kurum}|{baslik}|{link}".lower().strip()
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def kaydet(conn: sqlite3.Connection, haber: dict) -> bool:
    try:
        conn.execute(
            """INSERT INTO haberler
               (kurum, kategori, baslik, link, tarih, ozet, hash, ilk_gorulme)
               VALUES (:kurum, :kategori, :baslik, :link, :tarih, :ozet, :hash, :ilk_gorulme)""",
            haber,
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


# ── SCRAPING ──────────────────────────────────────────────────────────────────

def _get_url(url: str) -> requests.Response:
    """SSL sertifika hatası olan kamu siteleri için verify=False fallback destekli GET."""
    try:
        return requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    except requests.exceptions.SSLError:
        log.info(f"SSL hatası, doğrulamasız tekrar deneniyor: {url}")
        return requests.get(url, headers=HEADERS, timeout=TIMEOUT, verify=False)


def _decode_html(r: requests.Response) -> str:
    """UTF-8 öncelikli HTML decode (apparent_encoding'in Türkçe UTF-8'i bozmasını önler)."""
    try:
        return r.content.decode("utf-8")
    except UnicodeDecodeError:
        enc = r.apparent_encoding or "windows-1254"
        return r.content.decode(enc, errors="replace")


def fetch(url: str) -> BeautifulSoup | None:
    parsed = urlparse(url)
    kok_url = f"{parsed.scheme}://{parsed.netloc}"
    aday_urller = [url]
    if parsed.path and parsed.path not in ("/", ""):
        aday_urller.append(kok_url)

    son_hata = None
    for aday in aday_urller:
        try:
            r = _get_url(aday)
            r.raise_for_status()
            if aday != url:
                log.info(f"Fallback URL kullanıldı: {url} -> {aday}")
            return BeautifulSoup(_decode_html(r), "html.parser")
        except requests.HTTPError as e:
            son_hata = e
            if e.response is not None and e.response.status_code in (404, 403) and aday != aday_urller[-1]:
                continue
            break
        except requests.RequestException as e:
            son_hata = e
            break

    log.warning(f"Fetch hata {url}: {son_hata}")
    return None


def abs_link(base_url: str, href: str | None) -> str | None:
    if not href:
        return None
    href = href.strip()
    if KOTU_URL_RE.search(href):
        return None
    full = urljoin(base_url, href)
    # Aynı domain olmalı (dış linkler haber değil)
    base_host = urlparse(base_url).netloc
    full_host = urlparse(full).netloc
    if base_host and full_host and base_host not in full_host and full_host not in base_host:
        return None
    return full


def temizle(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def baslik_temizle(baslik: str) -> str:
    """Tarihi ve yaygın çöp ekleri soy."""
    temiz = TARIH_RE.sub("", baslik)
    # Baştaki/sondaki kısa tarih, saat veya gün adı kalıntıları (örn. "Kas03 ", "18:08", ", Pazartesi")
    temiz = re.sub(
        r"^(\s*(?:oca|şub|mar|nis|may|haz|tem|ağu|eyl|eki|kas|ara)[a-zğüşıöç]*\s*\d{1,2}\b"
        r"|\s*\d{2}:\d{2}\s*"
        r"|\s*,\s*(?:pazartesi|salı|çarşamba|perşembe|cuma|cumartesi|pazar)\b\s*"
        r"|\s*haber(?:ler)?\s+(?:\d{1,2}\s+[a-zğüşıöç]+\s*[•·-]?\s*\d{4}\s*)?)+",
        "",
        temiz,
        flags=re.IGNORECASE,
    )
    temiz = re.sub(
        r"(\s*,\s*(?:pazartesi|salı|çarşamba|perşembe|cuma|cumartesi|pazar)\b"
        r"|\s*,\s*\d{2}:\d{2})\s*$",
        "",
        temiz,
        flags=re.IGNORECASE,
    )
    # "Haberin Detayı", "Devamını Oku", "Daha Fazla", "Devamı", "OKU" gibi CTA artıkları
    temiz = re.sub(
        r"\s*(haberin\s+deta[yı]*|devamını\s+oku|devamı$|daha\s+fazla|tümünü\s+gör"
        r"|detay[ı]*\s+için|okumaya\s+devam|\boku$|>>|›|…).*$",
        "", temiz, flags=re.IGNORECASE,
    ).strip(" -–|,")
    return temiz


def haber_url_mu(url: str) -> bool:
    """URL gerçek bir haber sayfasına mı işaret ediyor?"""
    if not url:
        return False
    path = urlparse(url).path.lower()

    # Uzantı filtresi
    if re.search(r"\.(rar|zip|pdf|doc|xls|ppt|jpg|png|mp4)$", path):
        return False

    # Kesin kötü path segment'leri
    kotu_path = re.compile(
        r"/(hizmetler|kurumsal|projeler|birimler|galeri|video|fotograf"
        r"|meclis|ihale|butce|faaliyet|stratejik|vizyon|misyon"
        r"|iletisim|harita|sitemap|kvkk|gizlilik|cerez|login|giris"
        r"|kullanici|dashboard|ozgecmis|tarih|yonetim|uyeler"
        r"|komisyon|encumen|mevzuat|raporlar|yayinlar|ilanlar"
        r"|dosya|files|upload|download|arsiv)(/|$)",
        re.IGNORECASE,
    )
    if kotu_path.search(path):
        return False

    parts = [p for p in path.split("/") if p]

    # Haber işareti içeren path'ler
    haber_isaretleri = [
        "haber", "duyuru", "basin", "icerik", "detay",
        "news", "makale", "bulten", "aciklama", "gundem",
    ]
    path_haber = any(s in path for s in haber_isaretleri)

    if path_haber:
        # /haberler veya /tr/haberler → liste sayfası
        if len(parts) <= 1:
            return False

        slug = parts[-1].rstrip("/")
        slug_kelime = len(slug.split("-"))
        has_number  = bool(re.search(r"\d{4,}", slug))

        # Sayı var → kesinlikle haber
        if has_number:
            return True

        # Kısa, genel kategori slug'ı → liste/kategori sayfası
        # Örn: "genel-haberler", "kultur-sanat", "basin-aciklamalari"
        if slug_kelime <= 3:
            return False

        # Uzun slug (4+ kelime) → makul ölçüde haber URL'si
        return True

    # Sayısal ID ile biten slug → haber olabilir
    if re.search(r"-\d{4,}$", path) or re.search(r"/\d{5,}(/|$)", path):
        return True

    return False


def tarih_bul(oge: BeautifulSoup, baslik: str = "") -> str:
    """Önce element içinde, sonra başlıkta tarih ara."""
    # time[datetime]
    t = oge.find("time")
    if t and t.get("datetime"):
        return temizle(t["datetime"])

    # .tarih .date .news-date span gibi
    for sel in [".tarih", ".date", ".news-date", ".yayinTarihi",
                ".publishDate", ".created", "small"]:
        el = oge.select_one(sel)
        if el:
            m = TARIH_RE.search(el.get_text())
            if m:
                return m.group(0).strip()

    # Başlıktan al
    m = TARIH_RE.search(baslik)
    if m:
        return m.group(0).strip()

    return ""


# ─── Strateji A: CSS Selector ────────────────────────────────────────────────

def strateji_selector(soup: BeautifulSoup, kurum: dict) -> list[dict]:
    base     = kurum["url"]
    ad       = kurum["ad"]
    kategori = kurum["kategori"]
    sonuc    = []

    for sel in kurum["haber_selector"].split(","):
        sel   = sel.strip()
        ogeler = soup.select(sel)
        if not ogeler:
            continue

        for oge in ogeler[:60]:
            a   = oge.find("a", href=True)
            link = abs_link(base, a["href"] if a else None)
            if not link:
                continue

            baslik_raw = ""
            for bsel in kurum["baslik_selector"].split(","):
                tag = oge.select_one(bsel.strip())
                if tag:
                    baslik_raw = temizle(tag.get_text())
                    break
            if not baslik_raw:
                baslik_raw = temizle(a.get_text()) if a else ""

            baslik = baslik_temizle(baslik_raw)
            if len(baslik) < 12 or KOTU_BASLIK_RE.search(baslik):
                continue

            tarih = tarih_bul(oge, baslik_raw)
            p     = oge.find("p")
            ozet  = temizle(p.get_text())[:300] if p else ""

            sonuc.append({
                "kurum":       ad,
                "kategori":    kategori,
                "baslik":      baslik,
                "link":        link,
                "tarih":       tarih,
                "ozet":        ozet,
                "hash":        haber_hash(ad, baslik, link),
                "ilk_gorulme": datetime.now().isoformat(),
            })

        if sonuc:
            log.debug(f"{ad}: selector '{sel}' — {len(sonuc)} haber")
            return sonuc

    return sonuc


# ─── Strateji B: Tarih + Link tespiti (fallback) ─────────────────────────────

def strateji_tarih_link(soup: BeautifulSoup, kurum: dict) -> list[dict]:
    """
    Sayfadaki tüm <a> etiketlerini tara:
    - Haber benzeri URL → konteyneri incele
    - Aynı URL için en uzun başlığı seç (resim linki önce gelse de metin linki kazansın)
    """
    base     = kurum["url"]
    ad       = kurum["ad"]
    kategori = kurum["kategori"]

    # link → en iyi (baslik, konteyner) eşleşmesi
    adaylar: dict[str, dict] = {}

    for a in soup.find_all("a", href=True):
        link = abs_link(base, a["href"])
        if not link or not haber_url_mu(link):
            continue

        # Konteyner bul
        konteyner = a
        for _ in range(4):
            p = konteyner.parent
            if p and p.name in ("li", "article", "div", "section"):
                konteyner = p
                break

        # Başlık: önce <a> metni, sonra konteyner içindeki heading
        baslik_raw = temizle(a.get_text())
        if len(baslik_raw) < 12:
            for htag in konteyner.find_all(["h1","h2","h3","h4"]):
                t = temizle(htag.get_text())
                if len(t) > len(baslik_raw):
                    baslik_raw = t

        baslik = baslik_temizle(baslik_raw)
        if len(baslik) < 12 or KOTU_BASLIK_RE.search(baslik):
            continue

        # Aynı link için en uzun başlığı tut
        if link not in adaylar or len(baslik) > len(adaylar[link]["baslik"]):
            tarih = tarih_bul(konteyner, baslik_raw)
            p_tag = konteyner.find("p")
            ozet  = temizle(p_tag.get_text())[:300] if p_tag else ""
            adaylar[link] = {
                "kurum":       ad,
                "kategori":    kategori,
                "baslik":      baslik,
                "link":        link,
                "tarih":       tarih,
                "ozet":        ozet,
                "hash":        haber_hash(ad, baslik, link),
                "ilk_gorulme": datetime.now().isoformat(),
            }

    sonuc = list(adaylar.values())
    log.debug(f"{ad}: tarih+link stratejisi — {len(sonuc)} haber")
    return sonuc[:50]


def parse_haberler(soup: BeautifulSoup, kurum: dict) -> list[dict]:
    sonuc = strateji_selector(soup, kurum)
    if not sonuc:
        sonuc = strateji_tarih_link(soup, kurum)

    # Son kalite filtresi
    temiz = []
    gorulmus_baslik = set()
    for h in sonuc:
        if h["baslik"] in gorulmus_baslik:
            continue
        if not haber_url_mu(h["link"] or ""):
            continue
        gorulmus_baslik.add(h["baslik"])
        temiz.append(h)

    return temiz


# ── JSON EXPORT ───────────────────────────────────────────────────────────────

def json_export(conn: sqlite3.Connection, yeni: list[dict]):
    JSON_DIR.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    if yeni:
        p = JSON_DIR / f"yeni_{ts}.json"
        p.write_text(json.dumps(yeni, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info(f"JSON export: {p}")

    rows = conn.execute(
        "SELECT kurum, kategori, baslik, link, tarih, ozet, ilk_gorulme "
        "FROM haberler ORDER BY ilk_gorulme DESC"
    ).fetchall()
    cols = ["kurum", "kategori", "baslik", "link", "tarih", "ozet", "ilk_gorulme"]
    (JSON_DIR / "tum_haberler.json").write_text(
        json.dumps([dict(zip(cols, r)) for r in rows], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ── ANA DÖNGÜ ─────────────────────────────────────────────────────────────────

def _kurum_tara(kurum: dict) -> tuple[dict, list[dict] | None]:
    """Tek bir kurumu indir ve haberlerini ayrıştır (thread-safe)."""
    soup = fetch(kurum["url"])
    if not soup:
        return kurum, None
    return kurum, parse_haberler(soup, kurum)


def calistir(
    kategori_filtre: str | None = None,
    temizle_once: bool = True,
    workers: int = 8,
):
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    if temizle_once:
        silinen = temizle_cop(conn)
        if silinen:
            log.info(f"DB temizlendi: {silinen} çöp kayıt silindi")
            print(f"  DB temizlendi: {silinen} navigasyon/çöp kayıt silindi\n")

    kurumlar = TUM_KURUMLAR
    if kategori_filtre:
        kurumlar = [k for k in kurumlar if k["kategori"] == kategori_filtre]

    print(f"{'═'*65}")
    print(f"  Türkiye Kamu Haber Takibi — {datetime.now().strftime('%d.%m.%Y %H:%M')}")
    print(f"  {len(kurumlar)} kurum taranıyor  |  paralel: {workers} iş parçacığı")
    print(f"{'═'*65}")

    toplam_yeni: list[dict] = []
    kat_ozet: dict[str, dict] = {}
    onceki_kat = None

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for kurum, haberler in pool.map(_kurum_tara, kurumlar):
            kat = kurum["kategori"]
            if kat != onceki_kat:
                print(f"\n  ── {KATEGORI_ETIKET.get(kat, kat).upper()} ──")
                onceki_kat = kat
                kat_ozet.setdefault(kat, {"toplam": 0, "yeni": 0, "hata": 0})

            ad = kurum["ad"]
            if haberler is None:
                print(f"    ✗ {ad[:48]:<48} erişilemedi")
                kat_ozet[kat]["hata"] += 1
                continue

            yeni = [h for h in haberler if kaydet(conn, h)]

            toplam_yeni.extend(yeni)
            kat_ozet[kat]["toplam"] += len(haberler)
            kat_ozet[kat]["yeni"]   += len(yeni)

            yeni_str = f"\033[32m+{len(yeni)}\033[0m" if yeni else "─"
            print(f"    {'✓' if haberler else '?'} {ad[:45]:<45} {len(haberler):>3}  {yeni_str}")

            for h in yeni[:2]:
                print(f"        ↳ {h['baslik'][:65]}")

    json_export(conn, toplam_yeni)
    conn.close()

    print(f"\n{'═'*65}  ÖZET")
    for kat, s in kat_ozet.items():
        et = KATEGORI_ETIKET.get(kat, kat)
        print(f"  {et:<22} {s['toplam']:>4} haber  +{s['yeni']} yeni  {s['hata']} hata")
    print(f"{'─'*65}")
    print(f"  Toplam yeni : {len(toplam_yeni)}  |  DB: {DB_PATH.resolve()}")
    print(f"{'═'*65}\n")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Kamu kurumları haber tarayıcı")
    ap.add_argument("kategori", nargs="?", default=None, help="Kategori filtresi (belediye|bakanlık|cumhurbaskanligi|kurum)")
    ap.add_argument("--kat", dest="kat_flag", default=None, help="Kategori filtresi")
    ap.add_argument("--workers", type=int, default=8, help="Paralel tarama iş parçacığı sayısı (varsayılan: 8)")
    args = ap.parse_args()

    calistir(
        kategori_filtre=args.kat_flag or args.kategori,
        workers=args.workers,
    )
