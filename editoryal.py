"""
Editoryal filtre + yeniden yazma pipeline.

Adım 1 — Tüm işlenmemiş haber başlıklarını DeepSeek'a gönder,
          hangileri yayınlanmaya değer? seç.
Adım 2 — Seçilen haberleri Türk haber sitesi formatında yeniden yaz.
Adım 3 — DB + JSON'a kaydet.
"""

import sqlite3
import json
import time
import logging
import re
import requests
from datetime import datetime
from pathlib import Path

# yeniden_yaz modülünden paylaşılan fonksiyonları import et
from yeniden_yaz import (
    API_KEY,
    DEEPSEEK_API_URL,
    DEEPSEEK_MODEL,
    SYSTEM_PROMPT,
    _setup_logger,
    init_yeniden_yaz_tablosu,
    islenmemis_haberler,
    kaydet_yeniden_yazilmis,
    deepseek_yeniden_yaz,
    haber_sayfasi_cek,
    json_export_yeniden,
    slug_yap,
)

DB_PATH  = Path("haberler.db")
JSON_DIR = Path("json_export")
LOG_FILE = Path("editoryal.log")

log = _setup_logger("editoryal", LOG_FILE)

EDITORYAL_SISTEM = """Sen Türkiye'nin önde gelen bir haber sitesinin genel yayın yönetmenisin.
Sana toplu haber başlıkları ve kısa özetler gelecek. Her haberi Google Keşfet (Discover) ve SEO
potansiyeli açısından 1-10 arasında değerlendir ve SADECE puanı 7 ve üzeri olanları seç.

SEÇİM KRİTERLERİ (7-10 Puan — Bunları Seç):
1. Vatandaşın cebini, ulaşımını, günlük hayatını doğrudan etkileyen kararlar (zam, indirim, sosyal destek, ulaşım, imar, konut)
2. Önemli ekonomik/sosyal/mevzuat kararları, istihdam veya destek paketleri
3. Afet, acil durum, güvenlik ve kamu sağlığı uyarıları
4. Büyük ölçekli altyapı, ulaşım, teknoloji yatırımları ve projeler

ELEME KRİTERLERİ (1-6 Puan — Kesinlikle Seçme):
- Rutin protokol ziyaretleri, makam kabulleri, nezaket ziyaretleri
- Kutlama/anma/başsağlığı mesajları ve tören haberleri
- Spor kulübü ziyaretleri veya yerel kurs/etkinlik fotoğrafları
- Sadece "Meclis Gündemi", "Hizmet Tarifesi" gibi tek satırlık kurumsal menü başlıkları

YANIT FORMATI — sadece JSON, başka hiçbir şey yazma:
{
  "secilen_idler": [1, 5, 12, 23],
  "toplam_incelenen": 50,
  "toplam_secilen": 4,
  "gerekce": "Kısa editoryal not (1-2 cümle)"
}"""


# ── ADIM 1: EDİTORYAL FİLTRE ─────────────────────────────────────────────────

def editoryal_secim(
    haberler: list[dict],
    batch_boyut: int = 60,
    conn: sqlite3.Connection | None = None,
) -> list[int]:
    """
    Haberleri batch'ler halinde DeepSeek'a gönder, seçilen ID'leri döndür.
    conn verilirse elenenleri 'elendi', seçilenleri 'secildi' olarak işaretler.
    """
    if not haberler:
        return []

    secilen: list[int] = []
    batches = [haberler[i:i+batch_boyut] for i in range(0, len(haberler), batch_boyut)]

    for b_no, batch in enumerate(batches, 1):
        log.info(f"Editoryal batch {b_no}/{len(batches)} — {len(batch)} haber inceleniyor")

        # Başlık listesi oluştur
        liste_metni = ""
        for h in batch:
            ozet = h.get("ozet") or ""
            ozet_kisa = ozet[:80] + "…" if len(ozet) > 80 else ozet
            liste_metni += (
                f"ID:{h['id']} | [{h['kategori'].upper()}] {h['kurum']} | "
                f"{h['baslik']}"
                + (f" — {ozet_kisa}" if ozet_kisa else "")
                + "\n"
            )

        user_msg = (
            f"Aşağıdaki {len(batch)} haber başlığını incele ve yayınlanmaya "
            f"değer olanları seç:\n\n{liste_metni}"
        )

        payload = {
            "model": DEEPSEEK_MODEL,
            "messages": [
                {"role": "system", "content": EDITORYAL_SISTEM},
                {"role": "user",   "content": user_msg},
            ],
            "temperature": 0.3,  # editoryal karar = daha deterministik
            "max_tokens": 800,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type":  "application/json",
        }

        try:
            r = requests.post(DEEPSEEK_API_URL, json=payload, headers=headers, timeout=60)
            r.raise_for_status()
            raw  = r.json()["choices"][0]["message"]["content"]
            data = json.loads(raw)

            ids     = [int(x) for x in data.get("secilen_idler", [])]
            gerekce = data.get("gerekce", "")
            secilen.extend(ids)

            if conn is not None:
                secilen_set = set(ids)
                for h in batch:
                    durum = "secildi" if h["id"] in secilen_set else "elendi"
                    conn.execute(
                        "UPDATE haberler SET editoryal_durum = ? WHERE id = ? AND editoryal_durum IS NULL",
                        (durum, h["id"]),
                    )
                conn.commit()

            print(
                f"    Batch {b_no}: {len(batch)} incelendi → "
                f"{len(ids)} seçildi  |  {gerekce[:80]}"
            )
            log.info(f"Batch {b_no} seçilen ID'ler: {ids}")

        except Exception as e:
            log.error(f"Editoryal batch {b_no} hata: {e}")
            print(f"    ✗ Batch {b_no} hata: {e}")

        time.sleep(1.5)

    return secilen


# ── ADIM 2: SEÇİLENLERİ YENİDEN YAZ ─────────────────────────────────────────

def secilenleri_yeniden_yaz(
    conn: sqlite3.Connection,
    haberler: list[dict],
    secilen_idler: list[int],
    delay: float = 1.5,
) -> tuple[int, int]:
    id_map = {h["id"]: h for h in haberler}
    secilen_haberler = [id_map[i] for i in secilen_idler if i in id_map]

    basarili = hatali = 0

    for i, haber in enumerate(secilen_haberler, 1):
        print(
            f"  [{i:>3}/{len(secilen_haberler)}] ✍  "
            f"{haber['kurum'][:22]:<22}  {haber['baslik'][:48]}…"
        )

        link  = haber.get("link") or ""
        sayfa = haber_sayfasi_cek(link) if link else {"metin": "", "resimler": [], "basarili": False}
        resim_str = json.dumps(sayfa["resimler"], ensure_ascii=False) if sayfa["resimler"] else "[]"

        if sayfa["basarili"]:
            print(f"           → {len(sayfa['metin'].split())} kelime, {len(sayfa['resimler'])} resim çekildi")

        haber_zengin = {**haber, "_sayfa_metni": sayfa["metin"], "_resimler": sayfa["resimler"]}
        sonuc = deepseek_yeniden_yaz(haber_zengin)
        if not sonuc:
            print(f"           ✗ DeepSeek yanıt vermedi")
            hatali += 1
            time.sleep(delay)
            continue

        slug = slug_yap(sonuc.get("slug") or sonuc.get("yeni_baslik") or haber["baslik"])
        simdi = datetime.now()
        from datetime import timedelta
        yayin_dt = simdi + timedelta(minutes=(i - 1) * 18)

        kayit = {
            "haber_id":          haber["id"],
            "kurum":             haber["kurum"],
            "kaynak_kategori":   haber["kategori"],
            "haber_kategorisi":  sonuc.get("kategori", ""),
            "orijinal_baslik":   haber["baslik"],
            "orijinal_link":     haber.get("link"),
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
        print(f"           ✓ → {kayit['yeni_baslik'][:58]}")
        time.sleep(delay)

    return basarili, hatali


# ── ANA PIPELINE ──────────────────────────────────────────────────────────────

def calistir(
    limit: int = 5,
    kategori: str | None = None,
    kurum: str | None = None,
    delay: float = 1.5,
    batch: int = 60,
):
    if not API_KEY:
        print("\n[HATA] .env dosyasına DEEPSEEK_API_KEY ekle.\n")
        return

    conn = sqlite3.connect(DB_PATH)
    init_yeniden_yaz_tablosu(conn)

    # İşlenmemiş (ve daha önce elenmemiş) haberleri al
    haberler = islenmemis_haberler(conn, limit=limit, editoryal_filtre=True)

    if kategori:
        haberler = [h for h in haberler if h["kategori"] == kategori]
    if kurum:
        haberler = [h for h in haberler if kurum.lower() in h["kurum"].lower()]

    if not haberler:
        print("İşlenecek yeni haber yok.")
        conn.close()
        return

    print(f"\n{'═'*65}")
    print(f"  Editoryal Pipeline — {datetime.now().strftime('%d.%m.%Y %H:%M')}")
    print(f"  Adım 1: {len(haberler)} başlık DeepSeek editörüne gönderiliyor…")
    print(f"{'═'*65}\n")

    # ADIM 1 — Editoryal seçim
    secilen_idler = editoryal_secim(haberler, batch_boyut=batch, conn=conn)

    if not secilen_idler:
        print("\nDeepSeek hiç haber seçmedi.")
        conn.close()
        return

    secim_orani = len(secilen_idler) / len(haberler) * 100
    print(f"\n  Seçim: {len(secilen_idler)}/{len(haberler)} haber "
          f"(%{secim_orani:.0f}) yayına uygun bulundu")

    # Seçilenleri göster
    id_set = set(secilen_idler)
    print(f"\n{'─'*65}")
    print("  SEÇİLEN HABERLER:")
    print(f"{'─'*65}")
    for h in haberler:
        if h["id"] in id_set:
            print(f"  ✓ [{h['kategori']:<15}] {h['kurum'][:22]:<22}  {h['baslik'][:40]}")

    print(f"\n{'═'*65}")
    print(f"  Adım 2: {len(secilen_idler)} haber yeniden yazılıyor…")
    print(f"{'═'*65}\n")

    # ADIM 2 — Yeniden yaz
    basarili, hatali = secilenleri_yeniden_yaz(conn, haberler, secilen_idler, delay)

    # Export
    out = json_export_yeniden(conn)
    conn.close()

    print(f"\n{'═'*65}")
    print(f"  ÖZET")
    print(f"{'─'*65}")
    print(f"  İncelenen    : {len(haberler)}")
    print(f"  Seçilen      : {len(secilen_idler)}  (%{secim_orani:.0f})")
    print(f"  Yazılan      : {basarili}")
    print(f"  Hatalı       : {hatali}")
    print(f"  Export       : {out.resolve()}")
    print(f"{'═'*65}\n")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Editoryal filtre + yeniden yazma")
    ap.add_argument("--limit", type=int,   default=200,  help="İncelenecek max haber")
    ap.add_argument("--kat",   type=str,   default=None, help="Kategori filtresi")
    ap.add_argument("--kurum", type=str,   default=None, help="Kurum filtresi")
    ap.add_argument("--delay", type=float, default=1.5,  help="İstekler arası bekleme (sn)")
    ap.add_argument("--batch", type=int,   default=60,   help="Editoryal batch boyutu")
    args = ap.parse_args()

    calistir(
        limit=args.limit,
        kategori=args.kat,
        kurum=args.kurum,
        delay=args.delay,
        batch=args.batch,
    )
