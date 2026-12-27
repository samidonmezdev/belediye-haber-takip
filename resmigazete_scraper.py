#!/usr/bin/env python3
"""
Resmi Gazete (resmigazete.gov.tr) Çeşitli İlanlar Bölümü Scraper ve Çalıştırma Betiği
"""

import json
import os
import re
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from base_scraper import BaseScraper
from ilan_araclari import (
    db_hazirla,
    db_ilan_getir,
    db_ilan_kaydet_veya_guncelle,
    deepseek_rapor,
    detay_dosyaya_kaydet,
    eslesme_baglamlari,
    haric_mi,
    ilan_kodu_uret,
    tr_kucult,
)

# .env Yükleme
_env = Path(__file__).with_name(".env")
if _env.exists():
    for line in _env.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

ABLATIVE_SUFFIXES = (
    "rektörlüğünden",
    "bakanlığından",
    "başkanlığından",
    "müdürlüğünden",
    "komutanlığından",
    "kurumundan",
    "kurulundan",
    "bankasından",
    "valiliğinden",
    "kaymakamlığından",
    "ajansından",
    "enstitüsünden",
    "merkezinden",
)

ABLATIVE_REPLACEMENTS = {
    "rektörlüğünden": "Rektörlüğü",
    "bakanlığından": "Bakanlığı",
    "başkanlığından": "Başkanlığı",
    "müdürlüğünden": "Müdürlüğü",
    "komutanlığından": "Komutanlığı",
    "kurumundan": "Kurumu",
    "kurulundan": "Kurulu",
    "bankasından": "Bankası",
    "valiliğinden": "Valiliği",
    "kaymakamlığından": "Kaymakamlığı",
    "ajansından": "Ajansı",
    "enstitüsünden": "Enstitüsü",
    "merkezinden": "Merkezi",
}

NON_JOB_KEYWORDS = (
    "ihalelere katilmaktan yasaklama",
    "yasaklama karari",
    "asliye hukuk mahkemesi",
    "vakiflar yonetmeliginin",
    "tebligat",
    "kamulastirma",
    "duyuru metni iptal",
    "ilan iptali",
    "ilani iptali",
    "alim ilani iptal",
    "iptal ilani",
)

IMPLICIT_ROLE_TITLES = (
    ("sözleşmeli bilişim personeli", "Sözleşmeli Bilişim Personeli Alım İlanı"),
    ("öğretim üyesi", "Öğretim Üyesi Alım İlanı"),
    ("öğretim üyeleri", "Öğretim Üyesi Alım İlanı"),
    ("öğretim görevlisi", "Öğretim Görevlisi Alım İlanı"),
    ("araştırma görevlisi", "Araştırma Görevlisi Alım İlanı"),
    ("öğretim elemanı", "Öğretim Elemanı Alım İlanı"),
    ("uzman yardımcısı", "Uzman Yardımcısı Alım İlanı"),
    ("müfettiş yardımcısı", "Müfettiş Yardımcısı Alım İlanı"),
    ("denetçi yardımcısı", "Denetçi Yardımcısı Alım İlanı"),
    ("sözleşmeli personel", "Sözleşmeli Personel Alım İlanı"),
    ("memur", "Memur Alım İlanı"),
    ("mühendis", "Mühendis Alım İlanı"),
)


def clean_kurum_name(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", (raw or "")).strip().rstrip(":").strip()
    lower = tr_kucult(cleaned)
    for suffix, replacement in ABLATIVE_REPLACEMENTS.items():
        if lower.endswith(suffix):
            cleaned = cleaned[: len(cleaned) - len(suffix)] + replacement
            break
    return cleaned.strip()


def parse_cesitli_ilanlar_html(html: str, day: date) -> list[tuple[str, str, str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen = set()
    tarih_str = day.strftime("%d.%m.%Y")
    prefix = f"{day.year}/{day.month:02d}/"

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not re.match(r"^\d{8}-4-\d+\.(pdf|htm|html)$", href, flags=re.I):
            continue
        site_kodu = prefix + href
        if site_kodu in seen:
            continue
        seen.add(site_kodu)
        kurum = clean_kurum_name(a.get_text(" ", strip=True))
        if not kurum:
            continue
        items.append((site_kodu, kurum, "Resmi Gazete İlanı", tarih_str))

    return items


def extract_title_from_text(metin: str) -> str | None:
    lines = [re.sub(r"\s+", " ", l).strip() for l in (metin or "").splitlines() if l.strip()]
    if not lines:
        return None

    head_joined = " ".join(lines[:10])
    head_norm = tr_kucult(head_joined).replace("ı", "i")

    if any(kw in head_norm for kw in NON_JOB_KEYWORDS) or "iptal" in head_norm:
        return None

    # 1. İlk satırlarda açık başlık satırı ara (ör. "... ALIM İLANI", "... GİRİŞ SINAVI DUYURUSU")
    for line in lines[1:6]:
        line_low = tr_kucult(line)
        if len(line) <= 130 and any(
            marker in line_low
            for marker in ("alım ilanı", "alımı ilanı", "giriş sınavı", "personel alımı", "öğretim üyesi", "sözleşmeli bilişim")
        ):
            if not line.endswith(".") and "kanun" not in line_low:
                return line

    # 2. İlk paragrafta geçen kadro adından başlık türet
    head_tr = tr_kucult(" ".join(lines[:8]))
    for role_kw, title in IMPLICIT_ROLE_TITLES:
        if role_kw in head_tr:
            return title

    return None


class ResmiGazeteScraper(BaseScraper):
    def __init__(self, gun_sayisi: int = 7):
        super().__init__(
            base_url="https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/",
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) ilan-tarama"},
        )
        self.gun_sayisi = gun_sayisi

    def ilanlari_listele(self) -> list:
        tum_ilanlar = []
        bugun = date.today()

        for offset in range(self.gun_sayisi):
            gun = bugun - timedelta(days=offset)
            url = f"{self.base_url}{gun.year}/{gun.month:02d}/{gun.strftime('%Y%m%d')}-4.htm"
            try:
                r = self.session.get(url, timeout=20)
                if r.status_code == 404:
                    continue
                r.raise_for_status()
                r.encoding = r.apparent_encoding
                gun_ilanlari = parse_cesitli_ilanlar_html(r.text, gun)
                print(f"  [{gun.strftime('%d.%m.%Y')}] {len(gun_ilanlari)} çeşitli ilan bağlantısı bulundu.")
                tum_ilanlar.extend(gun_ilanlari)
            except Exception as e:
                print(f"  [{gun.strftime('%d.%m.%Y')}] Liste alınamadı: {e}")

        return tum_ilanlar

    def detay_indir(self, site_kodu: str) -> tuple[bytes, str]:
        url = f"{self.base_url}{site_kodu}"
        r = self.session.get(url, headers={"Referer": self.base_url}, timeout=60)
        r.raise_for_status()
        return r.content, r.headers.get("Content-Type", "application/pdf")


def main():
    db_hazirla()
    args = sys.argv[1:]
    gun_sayisi = 7
    if args and args[0].isdigit():
        gun_sayisi = int(args[0])
        args = args[1:]

    kelimeler = args or [
        "yazılım mühendis",
        "yazilim mühendis",
        "yazilim muhendis",
        "bilgisayar mühendis",
        "sözleşmeli bilişim",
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
    bekleme_sn = 0.3

    scraper = ResmiGazeteScraper(gun_sayisi=gun_sayisi)
    print(f"Resmi Gazete Çeşitli İlanlar taranıyor (Son {gun_sayisi} gün)…")
    print(f"Aranan kelimeler: {', '.join(kelimeler)}\n")

    ilanlar = scraper.ilanlari_listele()
    print(f"\nToplam {len(ilanlar)} Resmi Gazete bağlantısı bulundu, kontrol ediliyor…\n")

    eslesenler = []

    for i, (site_kodu, kurum, _varsayilan_baslik, tarih) in enumerate(ilanlar, 1):
        url = f"{scraper.base_url}{site_kodu}"
        # Benzersiz kod için kurum + site_kodu + tarih kullanıyoruz (aynı kurum aynı gün birden fazla PDF yayınlayabilir)
        md5_kod = ilan_kodu_uret(kurum, site_kodu, tarih)

        kayit = db_ilan_getir(md5_kod)
        if kayit:
            ilan_uuid, dosya_yolu_rel, rapor_cache = kayit
            tam_dosya_yolu = Path(__file__).parent / dosya_yolu_rel if dosya_yolu_rel else None
            if tam_dosya_yolu and tam_dosya_yolu.exists():
                icerik = tam_dosya_yolu.read_bytes()
                _, metin = detay_dosyaya_kaydet(ilan_uuid, icerik, "")
                baslik = extract_title_from_text(metin)
                if not baslik:
                    continue
                print(f"[{i}/{len(ilanlar)}] ZATEN VAR (MD5: {md5_kod[:8]}...) {kurum} — {baslik[:50]}")
                baglam = eslesme_baglamlari(baslik + " " + metin, kelimeler)
                if baglam and not haric_mi(kurum, baslik, metin, haric_kelimeler):
                    eslesenler.append(
                        (kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, rapor_cache)
                    )
                continue

        ilan_uuid = str(uuid.uuid4())
        try:
            icerik, content_type = scraper.detay_indir(site_kodu)
            dosya_yolu_rel, metin = detay_dosyaya_kaydet(ilan_uuid, icerik, content_type)
        except Exception as e:
            print(f"[{i}/{len(ilanlar)}] HATA {kurum}: {e}")
            continue

        baslik = extract_title_from_text(metin)
        if not baslik:
            # Personel alım ilanı değil (örn. ihale yasaklama kararı veya iptal ilanı) -> kaydetmeden temizle
            tam_dosya = Path(__file__).parent / dosya_yolu_rel
            if tam_dosya.exists():
                tam_dosya.unlink()
            continue

        baglam = eslesme_baglamlari(baslik + " " + metin, kelimeler)
        is_haric = haric_mi(kurum, baslik, metin, haric_kelimeler)

        if baglam and is_haric:
            print(f"[{i}/{len(ilanlar)}] HARİÇ    {kurum} — {baslik[:50]}")
            db_ilan_kaydet_veya_guncelle(
                ilan_uuid, md5_kod, kurum, baslik, tarih, url, dosya_yolu_rel, eslesme_durumu=-1
            )
            time.sleep(bekleme_sn)
            continue

        durum = "EŞLEŞTİ" if baglam else "-"
        print(f"[{i}/{len(ilanlar)}] YENİ [{durum:7}] {kurum} — {baslik[:50]}")

        db_ilan_kaydet_veya_guncelle(
            ilan_uuid,
            md5_kod,
            kurum,
            baslik,
            tarih,
            url,
            dosya_yolu_rel,
            eslesme_durumu=(1 if baglam else 0),
        )

        if baglam:
            eslesenler.append((kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, None))

        time.sleep(bekleme_sn)

    if eslesenler:
        print("\n" + "=" * 70)
        print(f"{len(eslesenler)} Resmi Gazete ilanında eşleşme var, Groq raporları hazırlanıyor…\n")

        rapor_md = Path(__file__).with_name("deepseek_raporu.md")
        with rapor_md.open("a", encoding="utf-8") as fd:
            for j, (kurum, baslik, tarih, md5_kod, ilan_uuid, baglam, metin, url, dosya_yolu_rel, rapor_cache) in enumerate(
                eslesenler, 1
            ):
                if rapor_cache:
                    try:
                        analiz_data = json.loads(rapor_cache)
                    except Exception:
                        analiz_data = {"ham_rapor": rapor_cache}
                else:
                    print(f"  [{j}/{len(eslesenler)}] Groq ile analiz ediliyor: {kurum} — {baslik}")
                    analiz_data = deepseek_rapor(metin, f"{kurum} - {baslik}")
                    db_ilan_kaydet_veya_guncelle(
                        ilan_uuid,
                        md5_kod,
                        kurum,
                        baslik,
                        tarih,
                        url,
                        dosya_yolu_rel,
                        eslesme_durumu=1,
                        deepseek_raporu=json.dumps(analiz_data, ensure_ascii=False),
                    )

                fd.write(
                    f"## {kurum} — {baslik} ({tarih})\n{url}\n\n```json\n{json.dumps(analiz_data, ensure_ascii=False, indent=2)}\n```\n\n---\n\n"
                )


if __name__ == "__main__":
    main()
