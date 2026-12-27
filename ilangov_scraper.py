#!/usr/bin/env python3
"""
ilan.gov.tr Özel Scraper ve Çalıştırma Betiği
"""

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# Ortak Modülleri Yükle
from base_scraper import BaseScraper
from ilan_araclari import (
    db_hazirla, ilan_kodu_uret, db_ilan_getir, db_ilan_kaydet_veya_guncelle,
    detay_dosyaya_kaydet, deepseek_rapor, eslesme_baglamlari, haric_mi
)

# .env Yükleme
_env = Path(__file__).with_name(".env")
if _env.exists():
    for line in _env.read_text().splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

ILAN_NO_RE = re.compile(r"^(YOK|DPB|RG|IK|SB)\d+$", re.IGNORECASE)
SEHIRLER = {
    "ADANA", "ADIYAMAN", "AFYONKARAHİSAR", "AĞRI", "AKSARAY", "AMASYA", "ANKARA",
    "ANTALYA", "ARDAHAN", "ARTVİN", "AYDIN", "BALIKESİR", "BARTIN", "BATMAN",
    "BAYBURT", "BİLECİK", "BİNGÖL", "BİTLİS", "BOLU", "BURDUR", "BURSA",
    "ÇANAKKALE", "ÇANKIRI", "ÇORUM", "DENİZLİ", "DİYARBAKIR", "DÜZCE", "EDİRNE",
    "ELAZIĞ", "ERZİNCAN", "ERZURUM", "ESKİŞEHİR", "GAZİANTEP", "GİRESUN",
    "GÜMÜŞHANE", "HAKKARİ", "HATAY", "IĞDIR", "ISPARTA", "İSTANBUL", "İZMİR",
    "KAHRAMANMARAŞ", "KARABÜK", "KARAMAN", "KARS", "KASTAMONU", "KAYSERİ",
    "KIRIKKALE", "KIRKLARELİ", "KIRŞEHİR", "KİLİS", "KOCAELİ", "KONYA", "KÜTAHYA",
    "MALATYA", "MANİSA", "MARDİN", "MERSİN", "MUĞLA", "MUŞ", "NEVŞEHİR", "NİĞDE",
    "ORDU", "OSMANİYE", "RİZE", "SAKARYA", "SAMSUN", "SİİRT", "SİNOP", "SİVAS",
    "ŞANLIURFA", "ŞIRNAK", "TEKİRDAĞ", "TOKAT", "TRABZON", "TUNCELİ", "UŞAK",
    "VAN", "YALOVA", "YOZGAT", "ZONGULDAK"
}


# ── Yardımcı Telegram Bildirimi ───────────────────────────────────────────────

def send_telegram(msg: str):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": msg[:4096],
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
            },
            timeout=15,
        ).raise_for_status()
        time.sleep(0.5)
    except Exception as e:
        print(f"  [Telegram Hatası] {e}")


# ── 1. Sadece ilan.gov.tr Sitesine Özel Scraper Sınıfı ───────────────────────

class IlanGovScraper(BaseScraper):
    def __init__(self):
        super().__init__(base_url="https://www.ilan.gov.tr")
        self.liste_url = f"{self.base_url}/ilan/kategori/8/kamu-akademik-personel"
        self.driver = None

    def _get_driver(self):
        if not self.driver:
            opts = Options()
            for arg in ["--headless", "--no-sandbox", "--disable-dev-shm-usage",
                        "--disable-gpu", "--window-size=1920,1080", "--lang=tr-TR"]:
                opts.add_argument(arg)
            opts.add_argument(
                "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
            self.driver = webdriver.Chrome(options=opts)
        return self.driver

    def _parse_sayfa(self, page_text: str) -> list:
        lines = [l.strip() for l in page_text.split("\n") if l.strip()]

        start = 0
        for i, l in enumerate(lines):
            if "Toplam" in l and "ilan" in l:
                start = i + 5
                break

        end = len(lines)
        for i, l in enumerate(lines[start:], start):
            if "Önceki" in l:
                end = i
                break

        chunk = lines[start:end]
        ilanlar = []
        i = 0
        while i < len(chunk):
            ilan_no = chunk[i]
            if ILAN_NO_RE.match(ilan_no):
                kurum = chunk[i - 2] if i >= 2 else ""
                baslik = chunk[i - 1] if i >= 1 else ""
                sehir = chunk[i + 1] if i + 1 < len(chunk) and chunk[i + 1].upper() in SEHIRLER else ""
                tarih = datetime.now().strftime("%d.%m.%Y")

                ilanlar.append((ilan_no, kurum, baslik, tarih, sehir))
            i += 1

        return ilanlar

    def ilanlari_listele(self, max_sayfa: int = 10) -> list:
        driver = self._get_driver()
        tum_ilanlar = []

        for page in range(1, max_sayfa + 1):
            url = self.liste_url if page == 1 else f"{self.liste_url}?currentPage={page}"
            print(f"  [Sayfa {page}] {url}")
            driver.get(url)
            try:
                WebDriverWait(driver, 15).until(
                    EC.presence_of_element_located(
                        (By.XPATH, "//*[contains(text(),'Toplam') and contains(text(),'ilan')]"))
                )
            except Exception:
                pass
            time.sleep(3)

            soup = BeautifulSoup(driver.page_source, "html.parser")
            text = soup.get_text(separator="\n", strip=True)
            sayfa_ilanlari = self._parse_sayfa(text)

            if not sayfa_ilanlari:
                break

            tum_ilanlar.extend(sayfa_ilanlari)
            time.sleep(1)

        return tum_ilanlar

    def detay_indir(self, site_kodu: str) -> tuple[bytes, str]:
        driver = self._get_driver()
        url = f"{self.base_url}/ilan/{site_kodu.lower()}"
        driver.get(url)
        time.sleep(2)
        soup = BeautifulSoup(driver.page_source, "html.parser")
        metin = soup.get_text(separator="\n", strip=True)
        return metin.encode("utf-8"), "text/plain; charset=utf-8"

    def close(self):
        if self.driver:
            self.driver.quit()


# ── 2. Ana Akış Mantığı ────────────────────────────────────────────────────────

def main():
    db_hazirla()
    scraper = IlanGovScraper()

    kelimeler = sys.argv[1:] or [
        "yazılım mühendisi",
        "yazılım mühendisligi",
        "yazılım",
        "YAZILIM",
        "mühendislik mezunu",
        "muhendislik mezunu",
        "mühendislik fakültesi",
        "mühendislik fakültelerinin",
        "mühendislik bölümleri",
        "mühendislik bölümlerinden",
        "herhangi bir lisans",
        "lisans mezunu",
        "lisans mezuniyeti",
        "en az lisans",
        "dört yıllık lisans",
        "4 yıllık lisans",
    ]
    bekleme_sn = 0.5

    print(f"[{datetime.now().strftime('%H:%M:%S')}] Tarama başlatılıyor...")
    print(f"Aranan kelimeler: {', '.join(kelimeler)}\n")

    try:
        raw_ilanlar = scraper.ilanlari_listele(max_sayfa=10)

        # Mükerrerleri filtreleme
        goruldu = set()
        tekrarsiz_ilanlar = []
        for site_kodu, kurum, baslik, tarih, sehir in raw_ilanlar:
            md5_kod = ilan_kodu_uret(kurum, baslik, site_kodu)
            if md5_kod not in goruldu:
                goruldu.add(md5_kod)
                tekrarsiz_ilanlar.append((site_kodu, kurum, baslik, tarih, sehir, md5_kod))

        print(f"\nToplam taranan benzersiz ilan sayısı: {len(tekrarsiz_ilanlar)}\n")

        eslesenler = []
        yeni_sayisi = 0

        for i, (site_kodu, kurum, baslik, tarih, sehir, md5_kod) in enumerate(tekrarsiz_ilanlar, 1):
            url = f"{scraper.base_url}/ilan/{site_kodu.lower()}"

            # Veritabanı Kontrolü
            kayit = db_ilan_getir(md5_kod)
            if kayit:
                ilan_uuid, dosya_yolu_rel, rapor_cache = kayit
                tam_dosya_yolu = Path(__file__).parent / dosya_yolu_rel if dosya_yolu_rel else None

                if tam_dosya_yolu and tam_dosya_yolu.exists():
                    print(f"[{i}/{len(tekrarsiz_ilanlar)}] ZATEN VAR (MD5: {md5_kod[:8]}...) {kurum} — {baslik[:40]}")
                    icerik = tam_dosya_yolu.read_bytes()
                    _, metin = detay_dosyaya_kaydet(ilan_uuid, icerik, "")
                    baglam = eslesme_baglamlari(baslik + " " + metin, kelimeler)

                    if baglam:
                        eslesenler.append(
                            (kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, rapor_cache))
                    continue

            # Yeni İlan: Detayı İndir
            ilan_uuid = str(uuid.uuid4())
            try:
                icerik, content_type = scraper.detay_indir(site_kodu)
                dosya_yolu_rel, metin = detay_dosyaya_kaydet(ilan_uuid, icerik, content_type)
            except Exception as e:
                print(f"[{i}/{len(tekrarsiz_ilanlar)}] HATA {kurum}: {e}")
                continue

            baglam = eslesme_baglamlari(baslik + " " + metin, kelimeler)
            durum = "EŞLEŞTİ" if baglam else "-"
            print(f"[{i}/{len(tekrarsiz_ilanlar)}] YENİ [{durum:7}] {kurum} — {baslik[:40]}")

            eslesme_kod = 1 if baglam else 0
            db_ilan_kaydet_veya_guncelle(ilan_uuid, md5_kod, kurum, baslik, tarih, url, dosya_yolu_rel,
                                         eslesme_durumu=eslesme_kod)

            if baglam:
                eslesenler.append((kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, None))
                yeni_sayisi += 1

                # Telegram Bildirimi
                msg = (
                    f"🎓 <b>Yeni Akademik İlan!</b>\n\n"
                    f"🏛️ <b>{kurum}</b>\n"
                    f"📌 {baslik}\n"
                    f"📍 {sehir}\n"
                    f"🔢 İlan No: <code>{site_kodu}</code>\n"
                    f"🔗 <a href=\"{url}\">İlana Git →</a>"
                )
                send_telegram(msg)

            time.sleep(bekleme_sn)

        # DeepSeek Raporlama Aşaması
        if eslesenler:
            print("\n" + "=" * 70)
            print(f"{len(eslesenler)} ilanda eşleşme var, DeepSeek raporları hazırlanıyor…\n")

            rapor_md = Path(__file__).with_name("deepseek_raporu.md")
            with rapor_md.open("a", encoding="utf-8") as fd:
                for j, (kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel,
                        rapor_cache) in enumerate(eslesenler, 1):
                    if rapor_cache:
                        try:
                            analiz_data = json.loads(rapor_cache)
                        except Exception:
                            analiz_data = {"ham_rapor": rapor_cache}
                    else:
                        print(f"  [{j}/{len(eslesenler)}] DeepSeek ile analiz ediliyor…")
                        analiz_data = deepseek_rapor(metin, f"{kurum} - {baslik}")
                        db_ilan_kaydet_veya_guncelle(
                            ilan_uuid, md5_kod, kurum, baslik, tarih, url, dosya_yolu_rel,
                            eslesme_durumu=1, deepseek_raporu=json.dumps(analiz_data, ensure_ascii=False)
                        )

                    fd.write(
                        f"## {kurum} — {baslik} ({tarih})\n{url}\n\n```json\n{json.dumps(analiz_data, ensure_ascii=False, indent=2)}\n```\n\n---\n\n")

        print(f"\nİşlem tamamlandı. {yeni_sayisi} yeni eşleşen ilan bulundu.")

    finally:
        scraper.close()


if __name__ == "__main__":
    main()