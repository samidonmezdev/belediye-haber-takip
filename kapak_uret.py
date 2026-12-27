#!/usr/bin/env python3
"""
Google Discover (Keşfet) ve NewsArticle Schema uyumlu
1200x675 px (16:9) özgün WebP kapak görseli üretici.
"""

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

GENISLIK = 1200
YUKSEKLIK = 675

FONT_BOLD_ADAYLAR = [
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONT_REG_ADAYLAR = [
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

# Kategoriye göre koyu editoryal renk paletleri: (sol_ust_rgb, sag_alt_rgb, vurgu_rgb)
KATEGORI_RENKLER = {
    "ekonomi":   ((11, 36, 71),   (25, 55, 109),  (245, 158, 11)),  # Lacivert + Altın
    "gundem":    ((15, 23, 42),   (30, 41, 59),   (239, 68, 68)),   # Koyu Slate + Kırmızı
    "teknoloji": ((17, 24, 39),   (49, 46, 129),  (56, 189, 248)),  # İndigo + Siyan
    "asayis":    ((24, 24, 27),   (63, 29, 56),   (244, 63, 94)),   # Koyu Antrasit + Mercan
    "spor":      ((6, 44, 48),    (5, 89, 91),    (16, 185, 129)),  # Zümrüt + Yeşil
    "ilan":      ((23, 37, 84),   (30, 58, 138),  (59, 130, 246)),  # Kraliyet Mavisi
    "dunya":     ((19, 42, 19),   (49, 87, 44),   (132, 204, 22)),  # Koyu Yeşil + Lime
}


def _font_yukle(adaylar: list[str], boyut: int) -> ImageFont.FreeTypeFont:
    for p in adaylar:
        if Path(p).exists():
            return ImageFont.truetype(p, boyut)
    return ImageFont.load_default()


def _satirlara_bol(draw: ImageDraw.ImageDraw, metin: str, font, max_genislik: int) -> list[str]:
    kelimeler = metin.split()
    satirlar = []
    aktif = ""
    for k in kelimeler:
        aday = f"{aktif} {k}".strip()
        bbox = draw.textbbox((0, 0), aday, font=font)
        if bbox[2] - bbox[0] <= max_genislik:
            aktif = aday
        else:
            if aktif:
                satirlar.append(aktif)
            aktif = k
    if aktif:
        satirlar.append(aktif)
    return satirlar[:4]


def kapak_uret(
    baslik: str,
    kurum: str,
    kategori: str,
    cikti_yolu: Path,
    site_adi: str = "KAMU HABER & İLAN",
    yazar_adi: str = "",
) -> Path:
    """
    1200x675 px boyutunda özgün WebP kapak görseli oluşturur.
    Dosya zaten varsa tekrar üretmez.
    """
    cikti_yolu.parent.mkdir(parents=True, exist_ok=True)
    if cikti_yolu.exists():
        return cikti_yolu

    kat_key = (kategori or "gundem").lower().strip()
    c1, c2, accent = KATEGORI_RENKLER.get(kat_key, KATEGORI_RENKLER["gundem"])

    img = Image.new("RGB", (GENISLIK, YUKSEKLIK), c1)
    draw = ImageDraw.Draw(img)

    # Yumuşak dikey degrade arka plan
    for y in range(YUKSEKLIK):
        oran = y / YUKSEKLIK
        r = int(c1[0] + (c2[0] - c1[0]) * oran)
        g = int(c1[1] + (c2[1] - c1[1]) * oran)
        b = int(c1[2] + (c2[2] - c1[2]) * oran)
        draw.line([(0, y), (GENISLIK, y)], fill=(r, g, b))

    # Dekoratif geometrik ızgara çizgileri (özgün görsel dokusu)
    for x in range(0, GENISLIK, 80):
        draw.line([(x, 0), (x, YUKSEKLIK)], fill=(255, 255, 255, 12), width=1)
    for y in range(0, YUKSEKLIK, 80):
        draw.line([(0, y), (GENISLIK, y)], fill=(255, 255, 255, 12), width=1)

    # Sol kenar vurgu şeridi
    draw.rectangle([(0, 0), (16, YUKSEKLIK)], fill=accent)

    # Üst bilgi rozetleri
    font_rozet = _font_yukle(FONT_BOLD_ADAYLAR, 22)
    font_kurum = _font_yukle(FONT_BOLD_ADAYLAR, 24)
    font_baslik = _font_yukle(FONT_BOLD_ADAYLAR, 50)
    font_alt = _font_yukle(FONT_REG_ADAYLAR, 22)

    kat_etiket = kat_key.upper()
    rozet_bbox = draw.textbbox((0, 0), kat_etiket, font=font_rozet)
    rozet_w = (rozet_bbox[2] - rozet_bbox[0]) + 36
    draw.rounded_rectangle([(72, 60), (72 + rozet_w, 108)], radius=8, fill=accent)
    draw.text((90, 71), kat_etiket, font=font_rozet, fill=(15, 23, 42))

    # Kurum adı
    kurum_kisa = (kurum or "Kamu Duyurusu")[:52].upper()
    draw.text((90 + rozet_w, 72), f"•  {kurum_kisa}", font=font_kurum, fill=(226, 232, 240))

    # Sağ üst site markası
    marka_bbox = draw.textbbox((0, 0), site_adi, font=font_rozet)
    marka_w = marka_bbox[2] - marka_bbox[0]
    draw.text((GENISLIK - marka_w - 72, 72), site_adi, font=font_rozet, fill=(148, 163, 184))

    # Ana Başlık
    satirlar = _satirlara_bol(draw, baslik, font_baslik, GENISLIK - 160)
    toplam_yukseklik = len(satirlar) * 68
    baslangic_y = max(175, (YUKSEKLIK - toplam_yukseklik) // 2 - 10)

    for idx, satir in enumerate(satirlar):
        y_pos = baslangic_y + idx * 68
        # Gölge
        draw.text((75, y_pos + 3), satir, font=font_baslik, fill=(0, 0, 0))
        # Metin
        draw.text((72, y_pos), satir, font=font_baslik, fill=(255, 255, 255))

    # Alt şerit (Yazar + Doğrulanmış Kaynak Rozeti)
    draw.line([(72, YUKSEKLIK - 100), (GENISLIK - 72, YUKSEKLIK - 100)], fill=accent, width=2)
    alt_sol = f"Resmi Kaynak: {kurum[:45]}" if kurum else "Resmi Kamu Duyurusu"
    draw.text((72, YUKSEKLIK - 72), alt_sol, font=font_alt, fill=(203, 213, 225))

    if yazar_adi:
        y_bbox = draw.textbbox((0, 0), yazar_adi, font=font_alt)
        yw = y_bbox[2] - y_bbox[0]
        draw.text((GENISLIK - yw - 72, YUKSEKLIK - 72), yazar_adi, font=font_alt, fill=accent)

    img.save(cikti_yolu, format="WEBP", quality=86, method=4)
    return cikti_yolu
