"""DB sorgulama yardımcısı — terminalde hızlı arama."""

import sqlite3
import sys
from pathlib import Path

DB_PATH = Path("haberler.db")


def sorgula(arama: str = "", kurum: str = "", kategori: str = "", limit: int = 20):
    if not DB_PATH.exists():
        print("DB bulunamadı. Önce scraper.py çalıştır.")
        return

    conn = sqlite3.connect(DB_PATH)
    q = "SELECT kurum, kategori, baslik, link, tarih, ilk_gorulme FROM haberler WHERE 1=1"
    params: list = []

    if arama:
        q += " AND (baslik LIKE ? OR ozet LIKE ?)"
        params += [f"%{arama}%", f"%{arama}%"]
    if kurum:
        q += " AND kurum LIKE ?"
        params.append(f"%{kurum}%")
    if kategori:
        q += " AND kategori LIKE ?"
        params.append(f"%{kategori}%")

    q += " ORDER BY ilk_gorulme DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(q, params).fetchall()
    conn.close()

    if not rows:
        print("Sonuç bulunamadı.")
        return

    for kurum_n, kat, baslik, link, tarih, gorulme in rows:
        print(f"\n[{kat.upper()}] {kurum_n}")
        print(f"  {baslik}")
        if tarih:
            print(f"  Tarih : {tarih}")
        if link:
            print(f"  Link  : {link}")
        print(f"  Kayıt : {gorulme[:16]}")

    print(f"\n── {len(rows)} sonuç ──")


def istatistik():
    if not DB_PATH.exists():
        print("DB yok.")
        return
    conn = sqlite3.connect(DB_PATH)
    total = conn.execute("SELECT COUNT(*) FROM haberler").fetchone()[0]

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    yw_total = (
        conn.execute("SELECT COUNT(*) FROM yeniden_yazilmis").fetchone()[0]
        if "yeniden_yazilmis" in tables
        else 0
    )

    print(f"\nToplam ham haber      : {total}")
    print(f"Yeniden yazılan makale: {yw_total}\n")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(haberler)")}
    if "editoryal_durum" in cols:
        durumlar = conn.execute(
            "SELECT COALESCE(editoryal_durum, 'bekliyor'), COUNT(*) "
            "FROM haberler GROUP BY 1 ORDER BY 2 DESC"
        ).fetchall()
        print("Editoryal durum:")
        for d, c in durumlar:
            print(f"  {d:<22} {c:>5}")
        print()

    # Kategori bazlı
    per_kat = conn.execute(
        "SELECT kategori, COUNT(*) FROM haberler GROUP BY kategori ORDER BY 2 DESC"
    ).fetchall()
    print("Kategoriye göre:")
    for kat, c in per_kat:
        bar = "█" * min(c // 10, 30)
        print(f"  {kat:<22} {c:>5}  {bar}")

    print()

    # Kurum bazlı top 20
    per_kurum = conn.execute(
        "SELECT kurum, COUNT(*) as c FROM haberler GROUP BY kurum ORDER BY c DESC LIMIT 20"
    ).fetchall()
    print("En fazla haber (ilk 20):")
    for k, c in per_kurum:
        bar = "█" * min(c // 5, 40)
        print(f"  {k[:30]:<30} {c:>4}  {bar}")

    conn.close()


def son_haberler(n: int = 20):
    if not DB_PATH.exists():
        print("DB yok.")
        return
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT kurum, kategori, baslik, ilk_gorulme FROM haberler "
        "ORDER BY ilk_gorulme DESC LIMIT ?", (n,)
    ).fetchall()
    conn.close()
    print(f"\nSon {n} haber:\n")
    for kurum_n, kat, baslik, gorulme in rows:
        print(f"  {gorulme[:16]}  [{kat:<15}]  {kurum_n[:20]:<20}  {baslik[:50]}")


YARDIM = """
Kullanım:
  python sorgula.py                          — istatistik
  python sorgula.py son [N]                  — son N haber (varsayılan 20)
  python sorgula.py <arama>                  — başlıkta ara
  python sorgula.py <arama> --kurum <ad>     — kurum filtreli ara
  python sorgula.py <arama> --kat <kategori> — kategori filtreli ara
    kategoriler: belediye | bakanlık | cumhurbaskanligi | kurum
"""

if __name__ == "__main__":
    args = sys.argv[1:]

    if not args or args[0] in ("istatistik", "stat"):
        istatistik()
    elif args[0] == "son":
        n = int(args[1]) if len(args) > 1 else 20
        son_haberler(n)
    elif args[0] in ("-h", "--help", "yardim"):
        print(YARDIM)
    else:
        arama   = args[0]
        kurum   = ""
        kategori = ""
        i = 1
        while i < len(args):
            if args[i] == "--kurum" and i + 1 < len(args):
                kurum = args[i + 1]; i += 2
            elif args[i] == "--kat" and i + 1 < len(args):
                kategori = args[i + 1]; i += 2
            else:
                i += 1
        sorgula(arama=arama, kurum=kurum, kategori=kategori)
