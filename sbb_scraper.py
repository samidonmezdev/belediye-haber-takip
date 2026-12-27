#!/usr/bin/env python3
"""
kamuilan.sbb.gov.tr Özel Scraper ve Çalıştırma Betiği
"""

import os
import re
import sys
import time
import uuid
import json
from pathlib import Path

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


# ── 1. Sadece SBB Sitesine Özel Scraper Fonksiyonları ─────────────────────────

# Hatalı kullanım:
# super().__init__(base_url="[https://kamuilan.sbb.gov.tr/]", ...)

# Doğru kullanım:
class SBBGovScraper(BaseScraper):
    def __init__(self):
        super().__init__(
            base_url="https://kamuilan.sbb.gov.tr/",
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) ilan-tarama"}
        )

    def ilanlari_listele(self) -> list:
        html = self.session.get(self.base_url, timeout=30).text
        ilanlar = {}

        # Manşet İlanları
        manset = re.findall(
            r"href='ilanDetay\.aspx\?kod=([^']+)'[^>]*>.*?"
            r"class ?='black'>([^<]+)</span>.*?class='patrol'>([^<]+)</span>"
            r".*?class='h5date' ?>([^<]+)<", html
        )
        for kod, kurum, baslik, tarih in manset:
            ilanlar[kod] = (kurum.strip(), baslik.strip(), tarih.strip())

        # Liste İlanları
        liste = re.findall(
            r"href='ilanDetay\.aspx\?kod=([^']+)'[^>]*>.*?"
            r"class='alt_p1'>([^<]+)</p><p class='alt_p2'>([^<]+)<em[^>]*>([^<]*)</em>", html
        )
        for kod, kurum, baslik, tarih in liste:
            ilanlar.setdefault(kod, (kurum.strip(), baslik.strip(), tarih.strip(" ()")))

        return [(kod, *v) for kod, v in ilanlar.items()]

    def detay_indir(self, site_kodu: str) -> tuple[bytes, str]:
        url = f"{self.base_url}ilanDetay.aspx?kod={site_kodu}"
        r = self.session.get(url, headers={"Referer": self.base_url}, timeout=60)
        if b"Arad\xc4\xb1\xc4\x9f\xc4\xb1n\xc4\xb1z sayfa bulunamad\xc4\xb1" in r.content:
            raise RuntimeError("404 Sayfa Bulunamadı")
        
        return r.content, r.headers.get("Content-Type", "")


# ── 2. Ana Akış Mantığı ────────────────────────────────────────────────────────

def main():
    db_hazirla()
    scraper = SBBGovScraper()

    kelimeler = sys.argv[1:] or [
        "yazılım mühendis",
        "yazilim mühendis",
        "yazilim muhendis",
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
    haric_kelimeler = ["araştırma görevli", "öğretim görevli"]
    bekleme_sn = 0.4

    print(f"Aranan kelimeler: {', '.join(kelimeler)}\n")
    
    # Siteden İlan Listesini Çek (Scraper Fonksiyonu)
    ilanlar = scraper.ilanlari_listele()
    print(f"{len(ilanlar)} ilan bulundu, kontrol ediliyor…\n")

    eslesenler = []

    for i, (site_kodu, kurum, baslik, tarih) in enumerate(ilanlar, 1):
        md5_kod = ilan_kodu_uret(kurum, baslik, tarih)
        url = f"{scraper.base_url}ilanDetay.aspx?kod={site_kodu}"

        # DB Kontrolü (Ağ isteği atmadan var mı bakıyoruz)
        kayit = db_ilan_getir(md5_kod)
        if kayit:
            ilan_uuid, dosya_yolu_rel, rapor_cache = kayit
            tam_dosya_yolu = Path(__file__).parent / dosya_yolu_rel if dosya_yolu_rel else None

            if tam_dosya_yolu and tam_dosya_yolu.exists():
                print(f"[{i}/{len(ilanlar)}] ZATEN VAR (MD5: {md5_kod[:8]}...) {kurum} — {baslik[:50]}")
                
                # Mevcut dosyadan oku
                icerik = tam_dosya_yolu.read_bytes()
                _, metin = detay_dosyaya_kaydet(ilan_uuid, icerik, "")
                baglam = eslesme_baglamlari(baslik + " " + metin, kelimeler)

                if baglam:
                    eslesenler.append((kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, rapor_cache))
                continue

        # Yeni İlan ise Detayı İndir (Scraper Fonksiyonu)
        ilan_uuid = str(uuid.uuid4())
        try:
            icerik, content_type = scraper.detay_indir(site_kodu)
            dosya_yolu_rel, metin = detay_dosyaya_kaydet(ilan_uuid, icerik, content_type)
        except Exception as e:
            print(f"[{i}/{len(ilanlar)}] HATA {kurum}: {e}")
            continue

        baglam = eslesme_baglamlari(baslik + " " + metin, kelimeler)
        is_haric = haric_mi(kurum, baslik, metin, haric_kelimeler)

        if baglam and is_haric:
            print(f"[{i}/{len(ilanlar)}] HARİÇ    {kurum} — {baslik[:50]}")
            db_ilan_kaydet_veya_guncelle(ilan_uuid, md5_kod, kurum, baslik, tarih, url, dosya_yolu_rel, eslesme_durumu=-1)
            time.sleep(bekleme_sn)
            continue

        durum = "EŞLEŞTİ" if baglam else "-"
        print(f"[{i}/{len(ilanlar)}] YENİ [{durum:7}] {kurum} — {baslik[:50]}")

        db_ilan_kaydet_veya_guncelle(ilan_uuid, md5_kod, kurum, baslik, tarih, url, dosya_yolu_rel, eslesme_durumu=(1 if baglam else 0))

        if baglam:
            eslesenler.append((kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, None))

        time.sleep(bekleme_sn)

    # DeepSeek Raporlama Aşaması
    if eslesenler:
        print("\n" + "=" * 70)
        print(f"{len(eslesenler)} ilanda eşleşme var, DeepSeek raporları hazırlanıyor…\n")

        rapor_txt = Path(__file__).with_name("eslesen_ilanlar.txt")
        rapor_md = Path(__file__).with_name("deepseek_raporu.md")

        with rapor_txt.open("a", encoding="utf-8") as f, rapor_md.open("a", encoding="utf-8") as fd:
            if rapor_md.stat().st_size == 0:
                fd.write(f"# DeepSeek İlan Raporu\n\nAranan: {', '.join(kelimeler)}\n\n")

            for j, (kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, rapor_cache) in enumerate(eslesenler, 1):
                f.write(f"{kurum}\t{baslik}\t{tarih}\t{url}\t{md5_kod}\n")

                if rapor_cache:
                    print(f"  [{j}/{len(eslesenler)}] DeepSeek raporu veritabanından alındı.")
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

                fd.write(f"## {kurum} — {baslik} ({tarih})\n{url}\n\n```json\n{json.dumps(analiz_data, ensure_ascii=False, indent=2)}\n```\n\n---\n\n")

if __name__ == "__main__":
    main()
