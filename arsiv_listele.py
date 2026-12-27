#!/usr/bin/env python3
"""ilanlararsiv.db (memurlar.net arşivi) içindeki eşleşen tüm ilanları
yıllara göre listeler, yıllık yazılım/bilgisayar/bilişim alım sayılarını özetler,
isteğe bağlı olarak SBP ilanlarını gizler ve seçilen ilanın detay metnini gösterir.
"""

import re
import sqlite3
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

DB_PATH = Path(__file__).with_name("ilanlararsiv.db")


def norm(text: str) -> str:
    s = unicodedata.normalize("NFKD", (text or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("ı", "i")
    return re.sub(r"\s+", " ", s).strip()


def clean_main_content(icerik: str) -> str:
    """Sayfa başındaki şikayet/menü ve sonundaki 'ÇOK OKUNANLAR' kısmını temizler."""
    if not icerik:
        return ""
    if "ÇOK OKUNANLAR" in icerik:
        icerik = icerik.split("ÇOK OKUNANLAR", 1)[0]
    if "Abone Ol\n" in icerik:
        icerik = icerik.split("Abone Ol\n", 1)[1]
    return icerik.strip()


def extract_relevant_excerpts(icerik: str) -> list[str]:
    """İlan metninde yazılım/bilgisayar/mühendis/kontenjan geçen önemli satırları döndürür."""
    body = clean_main_content(icerik)
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    excerpts = []
    keywords = ("yazilim", "bilisim", "cozumleyici", "programci", "muhendis", "kontenjan")
    for i, line in enumerate(lines):
        nl = norm(line)
        if any(k in nl for k in keywords):
            start = max(0, i - 1)
            end = min(len(lines), i + 2)
            snippet = " / ".join(lines[start:end])
            if snippet not in excerpts:
                excerpts.append(snippet)
        if len(excerpts) >= 12:
            break
    return excerpts


def extract_title_count(baslik: str) -> int | None:
    """Başlıktaki toplam kişi/kadro sayısını çıkarır (örn. '4.175 sözleşmeli' -> 4175)."""
    cleaned = re.sub(r"\b202[0-9]\b", "", baslik or "")
    cleaned = re.sub(r"\b(?:657|375|4/B)\b", "", cleaned)
    m = re.search(
        r"\b(\d{1,2}\.\d{3}|\d{1,4})\s+"
        r"(?:sözleşmeli|bilişim|uzman|mühendis|personel|memur|müfettiş|denetçi|"
        r"denetmen|kontrolör|işçi|subay|aday|yerel|ticaret|gelir|vergi|kadro|kişi)",
        cleaned,
        flags=re.I,
    )
    if not m:
        m = re.search(r"\b(\d{1,2}\.\d{3}|\d{1,4})\b", cleaned)
    if m:
        val = int(m.group(1).replace(".", ""))
        if 0 < val < 50000:
            return val
    return None


def analyze_row(baslik: str, icerik: str) -> dict:
    """İlanın bilişim/yazılım/bilgisayar mühendisliği kategorisini ve kontenjanını belirler."""
    body = clean_main_content(icerik)
    nb = norm(baslik)
    ni = norm(body)

    title_count = extract_title_count(baslik)
    has_sw = "yazilim muhendis" in ni or "yazilim muhendis" in nb
    is_sbp_or_it_title = (
        "sozlesmeli bilisim" in nb
        or "bilisim personeli" in nb
        or "bilisim uzman" in nb
        or "bilgi teknolojileri" in nb
        or "siber guvenlik" in nb
        or "yazilim" in nb
    )
    is_sbp_body = (
        "375 sayili kanun hukmunde kararnamenin ek 6" in ni
        or "buyuk olcekli bilgi islem" in ni
        or "sozlesmeli bilisim personeli" in ni
    )

    if is_sbp_or_it_title or is_sbp_body:
        sbp_body_count = None
        m_sbp = re.search(
            r"\b(\d{1,3})\s*(?:\([^)]+\)\s*)?(?:adet\s+|kişi\s+)?sözleşmeli\s+bilişim\s+personeli",
            body,
            flags=re.I,
        )
        if m_sbp:
            val = int(m_sbp.group(1))
            if 0 < val < 500:
                sbp_body_count = val
        kadro = sbp_body_count if sbp_body_count is not None else (title_count or 0)
        return {
            "kategori": "Bilişim / SBP",
            "dogrudan_yazilim_bilgisayar": True,
            "is_sbp": True,
            "toplam_kadro": title_count or kadro,
            "bilisim_kadro": kadro,
            "temiz_icerik": body,
            "onecikan_satirlar": extract_relevant_excerpts(icerik),
        }

    # Akademik ilan başlıklarını dışla
    if "ogretim uyesi" in nb or "ogretim gorevlisi" in nb or "arastirma gorevlisi" in nb:
        return {
            "kategori": "Akademik (Dışlandı)",
            "dogrudan_yazilim_bilgisayar": False,
            "is_sbp": False,
            "toplam_kadro": 0,
            "bilisim_kadro": None,
            "temiz_icerik": body,
            "onecikan_satirlar": [],
        }

    if has_sw:
        sub_count = 0
        lines = [l.strip() for l in body.splitlines() if l.strip()]
        seen_line_idxs = set()
        for i, line in enumerate(lines):
            nl = norm(line)
            if any(k in nl for k in ("yazilim muhendis", "bilisim uzman", "cozumleyici")):
                # Önce aynı satırda 'Çözümleyici: 1' veya '(10 kişilik)' veya '12 kişiyle' ara
                window = [(i, nl)]
                if i > 0:
                    window.append((i - 1, norm(lines[i - 1])))
                for idx_w, w_text in window:
                    if idx_w in seen_line_idxs:
                        continue
                    m = re.search(
                        r"(?:cozumleyici\s*:\s*(\d{1,3})\b|\b(\d{1,3})\s*(?:kisi|kisilik|kisiyle|adet|adete|kadro)\b)",
                        w_text,
                    )
                    if m:
                        val = int(m.group(1) or m.group(2))
                        if 0 < val < (title_count or 1000):
                            sub_count += val
                            seen_line_idxs.add(idx_w)
                            break
        return {
            "kategori": "Karma (Yazılım/Bilgisayar)",
            "dogrudan_yazilim_bilgisayar": True,
            "is_sbp": False,
            "toplam_kadro": title_count or 0,
            "bilisim_kadro": sub_count if (0 < sub_count <= (title_count or 1000)) else None,
            "temiz_icerik": body,
            "onecikan_satirlar": extract_relevant_excerpts(icerik),
        }

    return {
        "kategori": "Genel Lisans / Mühendislik",
        "dogrudan_yazilim_bilgisayar": False,
        "is_sbp": False,
        "toplam_kadro": title_count or 0,
        "bilisim_kadro": None,
        "temiz_icerik": body,
        "onecikan_satirlar": extract_relevant_excerpts(icerik),
    }


def print_ilan_detail(conn: sqlite3.Connection, ilan_id: int) -> None:
    row = conn.execute(
        "SELECT id, url, baslik, ilan_tarihi, kaynak_tarih, icerik FROM ilanlar WHERE id = ?",
        (ilan_id,),
    ).fetchone()
    if not row:
        print(f"\n[!] ID={ilan_id} olan ilan bulunamadı.")
        return
    id_, url, baslik, ilan_tarihi, kaynak_tarih, icerik = row
    info = analyze_row(baslik, icerik)
    print("\n" + "=" * 110)
    print(f"İLAN DETAYI [ID: {id_}] — {baslik}")
    print("=" * 110)
    print(f"Tarih    : {kaynak_tarih}")
    print(f"Kategori : {info['kategori']}")
    print(f"Kadro    : {info['bilisim_kadro'] if info['bilisim_kadro'] is not None else info['toplam_kadro']}")
    print(f"URL      : {url}")
    if info["onecikan_satirlar"]:
        print("-" * 110)
        print("ÖNE ÇIKAN YAZILIM / BİLGİSAYAR / MÜHENDİSLİK SATIRLARI:")
        for s in info["onecikan_satirlar"]:
            print(f"  • {s}")
    print("-" * 110)
    print("İLAN TAM METNİ:")
    print("-" * 110)
    print(info["temiz_icerik"])
    print("=" * 110 + "\n")


def main():
    args = sys.argv[1:]
    only_it = "--all" not in args
    no_sbp = "--no-sbp" in args

    # --id veya --detay parametresi varsa doğrudan o ilan(lar)ın detayını göster
    for i, arg in enumerate(args):
        if arg in ("--id", "--detay") and i + 1 < len(args):
            conn = sqlite3.connect(DB_PATH)
            for part in args[i + 1].split(","):
                if part.strip().isdigit():
                    print_ilan_detail(conn, int(part.strip()))
            conn.close()
            return

    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        """
        SELECT id, url, baslik, ilan_tarihi, kaynak_tarih, icerik
        FROM ilanlar
        ORDER BY kaynak_tarih DESC, id DESC
        """
    ).fetchall()

    enriched = []
    yearly = defaultdict(lambda: {
        "toplam_ilan": 0,
        "it_ilan": 0,
        "sbp_ilan": 0,
        "karma_ilan": 0,
        "sbp_kadro": 0,
        "karma_bilinen_kadro": 0,
    })

    for id_, url, baslik, ilan_tarihi, kaynak_tarih, icerik in rows:
        yil = (kaynak_tarih or "Bilinmiyor")[:4]
        info = analyze_row(baslik, icerik)
        item = {
            "id": id_,
            "yil": yil,
            "tarih": kaynak_tarih or "-",
            "baslik": baslik or "-",
            "url": url,
            **info,
        }
        enriched.append(item)

        y = yearly[yil]
        y["toplam_ilan"] += 1
        if info["dogrudan_yazilim_bilgisayar"]:
            y["it_ilan"] += 1
            if info["is_sbp"]:
                y["sbp_ilan"] += 1
                y["sbp_kadro"] += info["bilisim_kadro"] or 0
            else:
                y["karma_ilan"] += 1
                if info["bilisim_kadro"]:
                    y["karma_bilinen_kadro"] += info["bilisim_kadro"]

    # 1. YILLIK ÖZET TABLOSU
    print("=" * 116)
    print("YILLARA GÖRE AÇIKTAN YAZILIM / BİLGİSAYAR MÜHENDİSİ & BİLİŞİM ALIM ÖZETİ (2022 - 2026)")
    print("=" * 116)
    print(
        f"{'YIL':<6} | {'TÜM EŞLEŞEN':>12} | {'YAZILIM/BİLİŞİM İLANI':>22} | "
        f"{'DOĞRUDAN BİLİŞİM/SBP':>20} | {'KARMA İLAN (SBP HARİÇ)':>27} | {'NET BİLİŞİM KADROSU':>20}"
    )
    print("-" * 116)

    toplam_tum = 0
    toplam_it_ilan = 0
    toplam_sbp_ilan = 0
    toplam_karma_ilan = 0
    toplam_net_kadro = 0

    for yil in sorted(yearly.keys()):
        y = yearly[yil]
        net_kadro = y["sbp_kadro"] + y["karma_bilinen_kadro"]
        toplam_tum += y["toplam_ilan"]
        toplam_it_ilan += y["it_ilan"]
        toplam_sbp_ilan += y["sbp_ilan"]
        toplam_karma_ilan += y["karma_ilan"]
        toplam_net_kadro += net_kadro
        print(
            f"{yil:<6} | {y['toplam_ilan']:>12} | {y['it_ilan']:>22} | "
            f"{y['sbp_ilan']:>8} ilan ({y['sbp_kadro']:>4} kişi) | "
            f"{y['karma_ilan']:>8} ilan (+{y['karma_bilinen_kadro']:>3} kişi) | "
            f"{net_kadro:>15} kişi"
        )

    print("-" * 116)
    print(
        f"{'TOPLAM':<6} | {toplam_tum:>12} | {toplam_it_ilan:>22} | "
        f"{toplam_sbp_ilan:>8} ilan ({sum(v['sbp_kadro'] for v in yearly.values()):>4} kişi) | "
        f"{toplam_karma_ilan:>8} ilan (+{sum(v['karma_bilinen_kadro'] for v in yearly.values()):>3} kişi) | "
        f"{toplam_net_kadro:>15} kişi"
    )
    print("=" * 116)
    print()

    # 2. İLAN LİSTESİ
    shown = []
    for x in enriched:
        if only_it and not x["dogrudan_yazilim_bilgisayar"]:
            continue
        if no_sbp and x["is_sbp"]:
            continue
        shown.append(x)

    print(f"LİSTELENEN İLANLAR ({len(shown)} adet) {'[SBP GİZLENDİ]' if no_sbp else ''}")
    print("Komutlar: SBP gizlemek için: --no-sbp | Tüm 761 ilan için: --all | Detay görmek için: --detay <ID>")
    print("-" * 116)
    print(f"{'ID':>5} | {'TARİH':<11} | {'KATEGORİ':<26} | {'KADRO':>8} | {'BAŞLIK'}")
    print("-" * 116)

    current_year = None
    for item in shown:
        if item["yil"] != current_year:
            current_year = item["yil"]
            print(f"\n>>> {current_year} YILI <<<")
        kadro_str = (
            f"{item['bilisim_kadro']}"
            if item["bilisim_kadro"] is not None
            else (f"~{item['toplam_kadro']}*" if item["toplam_kadro"] else "-")
        )
        print(f"{item['id']:>5} | {item['tarih']:<11} | {item['kategori']:<26} | {kadro_str:>8} | {item['baslik']}")

    # Etkileşimli terminalde çalışıyorsa ilan seçip detay görme döngüsü
    if sys.stdin.isatty() and sys.stdout.isatty():
        while True:
            try:
                secim = input("\nDetayını görmek istediğiniz ilan ID'sini yazın (örn: 1228 veya 1228,1199 | Çıkış: Enter/q): ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not secim or secim.lower() == "q":
                break
            for part in secim.split(","):
                if part.strip().isdigit():
                    print_ilan_detail(conn, int(part.strip()))

    conn.close()


if __name__ == "__main__":
    main()
