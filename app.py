import calendar
import json
import re
import sqlite3
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, Request, Query
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
app = FastAPI(title="Kamu İlan Takip")

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "ilanlar.db"
ARCHIVE_DB_PATH = BASE_DIR / "ilanlararsiv.db"



from arsiv_listele import analyze_row


@app.get("/arsiv", response_class=HTMLResponse)
async def arsiv_listesi(
    request: Request,
    q: Optional[str] = Query(None, description="Arşiv ilanlarında ara"),
    yil: Optional[str] = Query(None, description="Yıl filtresi"),
    sadece_bilisim: int = Query(1, description="1: Sadece yazılım/bilişim, 0: Tümü"),
    sbp_gizle: int = Query(0, description="1: SBP ilanlarını gizle"),
):
    conn = sqlite3.connect(ARCHIVE_DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    where_clauses = []
    params = []
    if q:
        where_clauses.append("(baslik LIKE ? OR icerik LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%"])
    if yil:
        where_clauses.append("substr(kaynak_tarih, 1, 4) = ?")
        params.append(yil)

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    cursor.execute(
        f"""SELECT id, url, baslik, ilan_tarihi, kaynak_tarih, icerik, tarama_zamani
            FROM ilanlar {where_sql}
            ORDER BY kaynak_tarih DESC, id DESC""",
        params,
    )
    raw_rows = [dict(row) for row in cursor.fetchall()]

    # Yıllık özet için tüm kayıtları oku
    all_rows = [
        dict(r)
        for r in cursor.execute(
            "SELECT baslik, kaynak_tarih, icerik FROM ilanlar ORDER BY kaynak_tarih DESC"
        ).fetchall()
    ]
    conn.close()

    yillik_ozet = {}
    for r in all_rows:
        y = (r["kaynak_tarih"] or "Bilinmiyor")[:4]
        info = analyze_row(r["baslik"] or "", r["icerik"] or "")
        st = yillik_ozet.setdefault(
            y,
            {
                "yil": y,
                "toplam_ilan": 0,
                "it_ilan": 0,
                "sbp_ilan": 0,
                "karma_ilan": 0,
                "sbp_kadro": 0,
                "karma_kadro": 0,
                "net_kadro": 0,
            },
        )
        st["toplam_ilan"] += 1
        if info["dogrudan_yazilim_bilgisayar"]:
            st["it_ilan"] += 1
            if info["is_sbp"]:
                st["sbp_ilan"] += 1
                st["sbp_kadro"] += info["bilisim_kadro"] or 0
            else:
                st["karma_ilan"] += 1
                st["karma_kadro"] += info["bilisim_kadro"] or 0
            st["net_kadro"] = st["sbp_kadro"] + st["karma_kadro"]

    ilanlar = []
    for row in raw_rows:
        info = analyze_row(row.get("baslik") or "", row.get("icerik") or "")
        row.update(info)
        if sadece_bilisim and not info["dogrudan_yazilim_bilgisayar"]:
            continue
        if sbp_gizle and info["is_sbp"]:
            continue
        ilanlar.append(row)

    return templates.TemplateResponse(
        "arsiv.html",
        {
            "request": request,
            "ilanlar": ilanlar,
            "yillik_ozet": [yillik_ozet[k] for k in sorted(yillik_ozet.keys(), reverse=True)],
            "q": q or "",
            "secili_yil": yil or "",
            "sadece_bilisim": sadece_bilisim,
            "sbp_gizle": sbp_gizle,
            "total_count": len(ilanlar),
        },
    )
templates = Jinja2Templates(directory="templates")

TAG_KEYWORDS = {
    "Öğretim Üyesi": ("ogretim uye", "ogreti uye", "profesor", "docent"),
    "Öğretim Görevlisi": ("ogretim gorevl",),
    "Araştırma Görevlisi": ("arastirma gorevl",),
    "Öğretim Elemanı": ("ogretim eleman", "akademik personel"),
    "Sözleşmeli Bilişim Personeli": ("sbp", "sozlesmeli bilisim personeli", "sozlesmeli bilisim"),
    "Uzman": ("uzman", "mufettis", "denetci", "kontrolor", "meslek personeli"),
    "Mühendis": ("muhendis", "engineer"),
    "Bilişim": ("bilisim", "yazilim", "software", "bilgisayar", "siber guvenlik", "cozumleyici", "programci"),
    "Sağlık": ("saglik personeli", "hemsire", "tabip", "dis tabibi", "saglik teknikeri", "ebe", "eczaci", "fizyoterapist"),
    "Memur": ("memur",),
    "Sözleşmeli Personel": ("sozlesmeli personel", "sozlesmeli destek"),
}


def normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    return "".join(char for char in decomposed if not unicodedata.combining(char)).lower().replace("ı", "i")


def _match_single_tag(text: str) -> list[str]:
    norm = normalize_text(text)
    for tag, keywords in TAG_KEYWORDS.items():
        if any(keyword in norm for keyword in keywords):
            return [tag]
    return []


def is_iptal_ilan(ilan: dict) -> bool:
    return "iptal" in normalize_text(ilan.get("baslik") or "")


def infer_tags(ilan: dict) -> list[str]:
    if is_iptal_ilan(ilan):
        return []

    title_raw = ilan.get("baslik") or ""
    title_norm = normalize_text(title_raw)

    # 1. Önce yalnızca ilan başlığına bak
    matched = _match_single_tag(title_raw)
    if matched:
        return matched

    # Düzeltme ilanlarında başlıkta kadro geçmiyorsa gövdeden rastgele etiket üretme
    if "duzeltme" in title_norm or "duletme" in title_norm:
        return []

    # 2. Başlıkta kadro yoksa DeepSeek raporunun sadece 'pozisyon' alanına bak
    rapor_str = ilan.get("deepseek_raporu")
    if rapor_str:
        try:
            rapor_obj = json.loads(rapor_str)
            if isinstance(rapor_obj, dict):
                pozisyon = rapor_obj.get("pozisyon") or ""
                matched = _match_single_tag(pozisyon)
                if matched:
                    return matched
        except (ValueError, TypeError):
            pass

    # 3. Son çare olarak metin dosyasının yalnızca ilk 400 karakterlik başlık kısmına bak
    dosya_yolu = ilan.get("dosya_yolu")
    if dosya_yolu:
        path = BASE_DIR / dosya_yolu
        if path.suffix.lower() == ".txt" and path.is_file():
            try:
                head_text = path.read_text(encoding="utf-8")[:400]
                if "iptal" in normalize_text(head_text):
                    return []
                matched = _match_single_tag(head_text)
                if matched:
                    return matched
            except (OSError, UnicodeError):
                pass

    return []

app.mount("/detaylar", StaticFiles(directory="detaylar"), name="detaylar")
TR_MONTHS = {
    "ocak": 1,
    "subat": 2,
    "mart": 3,
    "nisan": 4,
    "mayis": 5,
    "haziran": 6,
    "temmuz": 7,
    "agustos": 8,
    "eylul": 9,
    "ekim": 10,
    "kasim": 11,
    "aralik": 12,
}

TR_MONTH_NAMES = {
    1: "Ocak",
    2: "Şubat",
    3: "Mart",
    4: "Nisan",
    5: "Mayıs",
    6: "Haziran",
    7: "Temmuz",
    8: "Ağustos",
    9: "Eylül",
    10: "Ekim",
    11: "Kasım",
    12: "Aralık",
}


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ayarlar (anahtar TEXT PRIMARY KEY, deger TEXT)"
    )
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(ilanlar)").fetchall()}
    if "takip_durumu" not in cols:
        conn.execute("ALTER TABLE ilanlar ADD COLUMN takip_durumu INTEGER DEFAULT 0")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS takvim_etkinlikleri (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ilan_id TEXT,
            kurum TEXT,
            ilan_baslik TEXT,
            etkinlik_baslik TEXT,
            tarih TEXT,
            aciklama TEXT,
            UNIQUE(ilan_id, tarih, etkinlik_baslik)
        )
        """
    )
    conn.commit()
    return conn


def _parse_single_tr_date(text: str, default_year: int) -> Optional[str]:
    text_clean = text.strip()
    if not text_clean:
        return None
    # YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})", text_clean)
    if m_iso:
        return m_iso.group(1)
    # DD.MM.YYYY
    m_dot = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", text_clean)
    if m_dot:
        d, m, y = int(m_dot.group(1)), int(m_dot.group(2)), int(m_dot.group(3))
        try:
            return date(y, m, d).isoformat()
        except ValueError:
            return None
    # "26 Ekim" or "26 Ekim 2026"
    m_tr = re.match(r"^(\d{1,2})\s+([A-Za-zÇĞİÖŞÜçğıöşü]+)(?:\s+(\d{4}))?$", text_clean)
    if m_tr:
        d = int(m_tr.group(1))
        m_name = normalize_text(m_tr.group(2))
        y = int(m_tr.group(3)) if m_tr.group(3) else default_year
        m = TR_MONTHS.get(m_name)
        if m:
            try:
                return date(y, m, d).isoformat()
            except ValueError:
                return None
    return None


def extract_ilan_calendar_events(ilan: dict) -> list[dict]:
    events: list[dict] = []
    seen: set[tuple[str, str]] = set()
    ref_year = date.today().year
    eklenme = ilan.get("eklenme_tarihi") or ""
    if len(eklenme) >= 4 and eklenme[:4].isdigit():
        ref_year = int(eklenme[:4])

    def add_event(raw_date: Optional[str], title: str, desc: str = ""):
        if not raw_date:
            return
        iso_date = _parse_single_tr_date(str(raw_date), ref_year)
        if not iso_date:
            return
        clean_title = (title or "Takvim Etkinliği").strip()
        key = (iso_date, clean_title.lower())
        if key not in seen:
            seen.add(key)
            events.append(
                {
                    "tarih": iso_date,
                    "etkinlik_baslik": clean_title,
                    "aciklama": (desc or "").strip(),
                }
            )

    rapor_str = ilan.get("deepseek_raporu")
    if rapor_str:
        try:
            rapor = json.loads(rapor_str)
            if isinstance(rapor, dict):
                add_event(
                    rapor.get("basvuru_baslangic"),
                    "Başvuru Başlangıcı",
                    rapor.get("basvuru_sekli") or "",
                )
                add_event(
                    rapor.get("basvuru_bitis"),
                    "Son Başvuru Tarihi",
                    rapor.get("basvuru_sekli") or "",
                )
                for ev in rapor.get("takvim_etkinlikleri") or []:
                    if isinstance(ev, dict):
                        ev_title = ev.get("baslik") or ev.get("aciklama") or "Takvim Etkinliği"
                        ev_desc = ev.get("aciklama") if ev.get("baslik") else ""
                        add_event(ev.get("tarih"), ev_title, ev_desc or "")
        except (ValueError, TypeError):
            pass

    raw_tarih = (ilan.get("tarih") or "").strip()
    if raw_tarih and not events:
        if " - " in raw_tarih:
            parts = raw_tarih.split(" - ", 1)
            add_event(parts[0], "Başvuru Başlangıcı", raw_tarih)
            add_event(parts[1], "Son Başvuru Tarihi", raw_tarih)
        else:
            add_event(raw_tarih, "İlan / Başvuru Tarihi", raw_tarih)

    events.sort(key=lambda x: x["tarih"])
    return events


def sync_ilan_to_calendar(conn: sqlite3.Connection, ilan: dict) -> list[dict]:
    ilan_id = ilan["id"]
    conn.execute("DELETE FROM takvim_etkinlikleri WHERE ilan_id = ?", (ilan_id,))
    if not ilan.get("takip_durumu"):
        conn.commit()
        return []
    events = extract_ilan_calendar_events(ilan)
    for ev in events:
        conn.execute(
            """
            INSERT OR IGNORE INTO takvim_etkinlikleri
                (ilan_id, kurum, ilan_baslik, etkinlik_baslik, tarih, aciklama)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                ilan_id,
                ilan.get("kurum") or "",
                ilan.get("baslik") or "",
                ev["etkinlik_baslik"],
                ev["tarih"],
                ev["aciklama"],
            ),
        )
    conn.commit()
    return events


def get_saved_filter(conn: sqlite3.Connection) -> Optional[dict]:
    row = conn.execute(
        "SELECT deger FROM ayarlar WHERE anahtar = 'varsayilan_filtre'"
    ).fetchone()
    if not row or not row["deger"]:
        return None
    try:
        data = json.loads(row["deger"])
        return data if isinstance(data, dict) else None
    except (ValueError, TypeError):
        return None


def save_filter(
    conn: sqlite3.Connection,
    q: str,
    durum: Optional[int],
    selected_tags: list[str],
    takip: Optional[int] = None,
) -> None:
    payload = json.dumps(
        {
            "q": q or "",
            "durum": durum,
            "selected_tags": selected_tags,
            "takip": takip,
        },
        ensure_ascii=False,
    )
    conn.execute(
        "INSERT INTO ayarlar (anahtar, deger) VALUES ('varsayilan_filtre', ?) "
        "ON CONFLICT(anahtar) DO UPDATE SET deger = excluded.deger",
        (payload,),
    )
    conn.commit()


def clear_saved_filter(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM ayarlar WHERE anahtar = 'varsayilan_filtre'")
    conn.commit()


@app.get("/", response_class=HTMLResponse)
async def ilan_listesi(
    request: Request,
    q: Optional[str] = Query(None, description="Arama kelimesi"),
    durum: Optional[Literal["", "-1", "0", "1"]] = Query(None, description="Eşleşme durumu filtresi"),
    takip: Optional[Literal["", "0", "1"]] = Query(None, description="Takip durumu filtresi"),
    tag: Optional[list[str]] = Query(None, description="İlan etiketi filtresi"),
    save: Optional[str] = Query(None, description="Mevcut filtreyi kaydet"),
    reset: Optional[str] = Query(None, description="Kayıtlı ve aktif filtreyi sıfırla"),
    page: int = Query(1, ge=1, description="Sayfa numarası"),
):
    conn = get_db_connection()
    cursor = conn.cursor()

    if reset:
        clear_saved_filter(conn)
        q = ""
        durum_val = None
        takip_val = None
        selected_tags = []
    else:
        has_explicit_filter_params = any(
            k in request.query_params for k in ("q", "durum", "takip", "tag", "save")
        )
        if has_explicit_filter_params:
            durum_val = int(durum) if durum else None
            takip_val = int(takip) if takip else None
            selected_tags = [t for t in (tag or []) if t]
            if save:
                save_filter(conn, q or "", durum_val, selected_tags, takip_val)
        else:
            kayitli = get_saved_filter(conn)
            if kayitli:
                q = kayitli.get("q") or ""
                raw_durum = kayitli.get("durum")
                durum_val = int(raw_durum) if raw_durum is not None and str(raw_durum) != "" else None
                raw_takip = kayitli.get("takip")
                takip_val = int(raw_takip) if raw_takip is not None and str(raw_takip) != "" else None
                selected_tags = [t for t in (kayitli.get("selected_tags") or []) if t]
            else:
                q = ""
                durum_val = None
                takip_val = None
                selected_tags = []

    durum = durum_val
    takip_filter = takip_val
    kayitli_filtre = get_saved_filter(conn)
    limit = 15
    offset = (page - 1) * limit

    where_clauses = []
    params = []

    if q:
        where_clauses.append("(kurum LIKE ? OR baslik LIKE ?)")
        search_term = f"%{q}%"
        params.extend([search_term, search_term])

    if durum is not None:
        where_clauses.append("eslesme_durumu = ?")
        params.append(durum)

    if takip_filter is not None:
        where_clauses.append("COALESCE(takip_durumu, 0) = ?")
        params.append(takip_filter)

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    query = f"""
            SELECT id, ilan_kodu, kurum, baslik, tarih, url, dosya_yolu, eslesme_durumu,
                   COALESCE(takip_durumu, 0) AS takip_durumu, deepseek_raporu, eklenme_tarihi
            FROM ilanlar 
            {where_sql}
            ORDER BY eklenme_tarihi DESC, ilan_kodu DESC
        """
    cursor.execute(query, params)
    ilanlar = [dict(row) for row in cursor.fetchall() if not is_iptal_ilan(dict(row))]
    for ilan in ilanlar:
        ilan["tags"] = infer_tags(ilan)

    tag_options = list(TAG_KEYWORDS)
    if selected_tags:
        ilanlar = [ilan for ilan in ilanlar if any(t in ilan["tags"] for t in selected_tags)]
    total_count = len(ilanlar)
    ilanlar = ilanlar[offset:offset + limit]

    cursor.execute("SELECT COUNT(*) FROM ilanlar WHERE eslesme_durumu = 1")
    eslesen_sayisi = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM ilanlar WHERE COALESCE(takip_durumu, 0) = 1")
    takip_sayisi = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM ilanlar")
    toplam_ilan_sayisi = cursor.fetchone()[0]

    conn.close()

    total_pages = (total_count + limit - 1) // limit

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "ilanlar": ilanlar,
            "q": q or "",
            "durum": durum,
            "takip": takip_filter,
            "tag": selected_tags[0] if selected_tags else "",
            "selected_tags": selected_tags,
            "has_saved_filter": bool(kayitli_filtre),
            "tag_options": tag_options,
            "page": page,
            "total_pages": total_pages,
            "total_count": total_count,
            "eslesen_sayisi": eslesen_sayisi,
            "takip_sayisi": takip_sayisi,
            "toplam_ilan_sayisi": toplam_ilan_sayisi,
        },
    )


@app.post("/ilan/{kod}/takip")
@app.get("/ilan/{kod}/takip")
async def ilan_takip_degistir(request: Request, kod: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM ilanlar WHERE id = ? OR ilan_kodu = ?", (kod, kod))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return RedirectResponse(url="/", status_code=303)

    ilan_dict = dict(row)
    yeni_durum = 0 if ilan_dict.get("takip_durumu") == 1 else 1
    cursor.execute(
        "UPDATE ilanlar SET takip_durumu = ? WHERE id = ?",
        (yeni_durum, ilan_dict["id"]),
    )
    ilan_dict["takip_durumu"] = yeni_durum
    sync_ilan_to_calendar(conn, ilan_dict)
    conn.close()

    referer = request.headers.get("referer") or f"/ilan/{ilan_dict['id']}"
    return RedirectResponse(url=referer, status_code=303)


@app.get("/takvim", response_class=HTMLResponse)
async def takvim_sayfasi(
    request: Request,
    yil: Optional[int] = Query(None, description="Takvim yılı"),
    ay: Optional[int] = Query(None, description="Takvim ayı"),
):
    conn = get_db_connection()
    cursor = conn.cursor()

    # Takip edilen tüm ilanların takvim etkinliklerini senkronize tut
    cursor.execute("SELECT * FROM ilanlar WHERE COALESCE(takip_durumu, 0) = 1")
    takip_edilen_ilanlar = [dict(r) for r in cursor.fetchall()]
    for ilan in takip_edilen_ilanlar:
        sync_ilan_to_calendar(conn, ilan)

    cursor.execute(
        """
        SELECT id, ilan_id, kurum, ilan_baslik, etkinlik_baslik, tarih, aciklama
        FROM takvim_etkinlikleri
        ORDER BY tarih ASC, id ASC
        """
    )
    etkinlikler = [dict(r) for r in cursor.fetchall()]
    conn.close()

    bugun = date.today()
    for ev in etkinlikler:
        try:
            ev_date = date.fromisoformat(ev["tarih"][:10])
            fark = (ev_date - bugun).days
            ev["kalan_gun"] = fark
        except ValueError:
            ev["kalan_gun"] = None

    secili_yil = yil or bugun.year
    secili_ay = ay or bugun.month
    if secili_ay < 1:
        secili_ay = 12
        secili_yil -= 1
    elif secili_ay > 12:
        secili_ay = 1
        secili_yil += 1

    cal = calendar.Calendar(firstweekday=0)
    ay_gunleri = cal.monthdatescalendar(secili_yil, secili_ay)
    gun_etkinlikleri: dict[str, list[dict]] = {}
    for ev in etkinlikler:
        gun_key = ev["tarih"][:10]
        gun_etkinlikleri.setdefault(gun_key, []).append(ev)

    onceki_ay = secili_ay - 1 if secili_ay > 1 else 12
    onceki_yil = secili_yil if secili_ay > 1 else secili_yil - 1
    sonraki_ay = secili_ay + 1 if secili_ay < 12 else 1
    sonraki_yil = secili_yil if secili_ay < 12 else secili_yil + 1

    return templates.TemplateResponse(
        "takvim.html",
        {
            "request": request,
            "etkinlikler": etkinlikler,
            "takip_edilen_ilanlar": takip_edilen_ilanlar,
            "ay_gunleri": ay_gunleri,
            "gun_etkinlikleri": gun_etkinlikleri,
            "secili_yil": secili_yil,
            "secili_ay": secili_ay,
            "secili_ay_adi": TR_MONTH_NAMES.get(secili_ay, str(secili_ay)),
            "onceki_yil": onceki_yil,
            "onceki_ay": onceki_ay,
            "sonraki_yil": sonraki_yil,
            "sonraki_ay": sonraki_ay,
            "bugun_iso": bugun.isoformat(),
        },
    )


@app.get("/takvim.ics")
async def takvim_ics_indir():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, ilan_id, kurum, ilan_baslik, etkinlik_baslik, tarih, aciklama
        FROM takvim_etkinlikleri
        ORDER BY tarih ASC, id ASC
        """
    )
    etkinlikler = [dict(r) for r in cursor.fetchall()]
    conn.close()

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Kamu Ilan Takip//TR",
        "CALSCALE:GREGORIAN",
    ]
    now_str = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    for ev in etkinlikler:
        dt_clean = ev["tarih"][:10].replace("-", "")
        if len(dt_clean) != 8 or not dt_clean.isdigit():
            continue
        summary = f"[{ev['etkinlik_baslik']}] {ev['kurum']} - {ev['ilan_baslik']}"
        desc = ev.get("aciklama") or ""
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:ilan-{ev['id']}-{dt_clean}@kamuilantakip.local",
                f"DTSTAMP:{now_str}",
                f"DTSTART;VALUE=DATE:{dt_clean}",
                f"SUMMARY:{summary}",
                f"DESCRIPTION:{desc}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    ics_content = "\r\n".join(lines) + "\r\n"
    return Response(
        content=ics_content,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="kamu_ilan_takvimi.ics"'},
    )


@app.get("/ilan/{kod}", response_class=HTMLResponse)
async def ilan_detay(request: Request, kod: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM ilanlar WHERE id = ? OR ilan_kodu = ?", (kod, kod))
    ilan = cursor.fetchone()
    if not ilan:
        conn.close()
        return templates.TemplateResponse("404.html", {"request": request}, status_code=404)

    # İlan verisini dict'e dönüştürün ki müdahale edebilelim
    ilan_dict = dict(ilan)
    cursor.execute(
        "SELECT etkinlik_baslik, tarih, aciklama FROM takvim_etkinlikleri WHERE ilan_id = ? ORDER BY tarih ASC",
        (ilan_dict["id"],),
    )
    kayitli_takvim = [dict(r) for r in cursor.fetchall()]
    conn.close()

    # DeepSeek raporu string ise JSON nesnesine çeviriyoruz
    rapor_data = None
    if ilan_dict.get("deepseek_raporu"):
        try:
            rapor_data = json.loads(ilan_dict["deepseek_raporu"])
        except Exception:
            rapor_data = None

    metin = ""
    if ilan_dict.get("dosya_yolu"):
        dosya_yolu = BASE_DIR / ilan_dict["dosya_yolu"]
        if dosya_yolu.exists() and not str(dosya_yolu).lower().endswith(".pdf"):
            try:
                metin = dosya_yolu.read_text(encoding="utf-8")
            except Exception:
                metin = "Dosya metin olarak okunamadı."

    return templates.TemplateResponse(
        "detay.html",
        {
            "request": request,
            "ilan": ilan_dict,
            "rapor": rapor_data,  # Şablona doğrudan 'rapor' değişkenini gönderiyoruz
            "kayitli_takvim": kayitli_takvim,
            "metin": metin,
        },
    )