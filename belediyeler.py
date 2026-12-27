"""
Türkiye haber kaynakları:
  - 81 il belediyesi (30 büyükşehir + 51 il)
  - 17 bakanlık
  - Cumhurbaşkanlığı / TBMM / yüksek yargı
  - Önemli devlet kurumları

Her kurum dict'i:
  ad        : gösterim adı
  kategori  : belediye | bakanlık | cumhurbaskanligi | kurum
  url       : haber/duyuru sayfası
  buyuksehir: (sadece belediyeler) True/False
"""

# ── ORTAK SELECTOR SETLERİ ────────────────────────────────────────────────────
_BEL = {
    "haber_selector": (
        ".haber-listesi .item, .news-list .item, .news-list-item, "
        "article.haber, .haber-item, .news-item, article"
    ),
    "baslik_selector": "h1, h2, h3, .baslik, .title, .card-title",
    "tarih_selector": ".tarih, .date, time, .news-date",
}

_GOV = {
    "haber_selector": (
        ".haberler .haber, .news-list .news-item, .basin-bulteni, "
        ".duyuru-liste .item, article, .haber-liste li"
    ),
    "baslik_selector": "h1, h2, h3, .baslik, .title, .haber-baslik",
    "tarih_selector": ".tarih, .date, time, .news-date, .yayinTarihi",
}


def _bel(il, url, buyuksehir=False, **kw):
    return {
        "ad": il,
        "kategori": "belediye",
        "buyuksehir": buyuksehir,
        "url": url,
        **_BEL,
        **kw,
    }


def _gov(ad, kategori, url, **kw):
    return {
        "ad": ad,
        "kategori": kategori,
        "url": url,
        **_GOV,
        **kw,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 1) BELEDİYELER — 30 Büyükşehir
# ══════════════════════════════════════════════════════════════════════════════
BUYUKSEHIRLER = [
    _bel("Adana",          "https://www.adana.bel.tr/haberler",                 True),
    _bel("Ankara",         "https://www.ankara.bel.tr/haberler",                True),
    _bel("Antalya",        "https://www.antalya.bel.tr/haberler",               True),
    _bel("Aydın",          "https://www.aydin.bel.tr/haberler",                 True),
    _bel("Balıkesir",      "https://www.balikesir.bel.tr/haberler",             True),
    _bel("Bursa",          "https://www.bursa.bel.tr/haberler",                 True),
    _bel("Denizli",        "https://www.denizli.bel.tr/haberler",               True),
    _bel("Diyarbakır",     "https://www.diyarbakir.bel.tr/haberler",            True),
    _bel("Erzurum",        "https://www.erzurum.bel.tr/haberler",               True),
    _bel("Eskişehir",      "https://www.eskisehir.bel.tr/haberler",             True),
    _bel("Gaziantep",      "https://www.gaziantep.bel.tr/haberler",             True),
    _bel("Hatay",          "https://www.hatay.bel.tr/haberler",                 True),
    _bel("İstanbul",       "https://ibb.istanbul/gundem/haberler",              True),
    _bel("İzmir",          "https://www.izmir.bel.tr/tr/Haberler/154/2",        True),
    _bel("Kahramanmaraş",  "https://www.kahramanmaras.bel.tr/haberler",         True),
    _bel("Kayseri",        "https://www.kayseri.bel.tr/haberler",               True),
    _bel("Kocaeli",        "https://www.kocaeli.bel.tr/haberler",               True),
    _bel("Konya",          "https://www.konya.bel.tr/haberler",                 True),
    _bel("Malatya",        "https://www.malatya.bel.tr/haberler",               True),
    _bel("Manisa",         "https://www.manisa.bel.tr/haberler",                True),
    _bel("Mardin",         "https://www.mardin.bel.tr/haberler",                True),
    _bel("Mersin",         "https://www.mersin.bel.tr/haberler",                True),
    _bel("Muğla",          "https://www.mugla.bel.tr/haberler",                 True),
    _bel("Ordu",           "https://www.ordu.bel.tr/haberler",                  True),
    _bel("Sakarya",        "https://www.sakarya.bel.tr/haberler",               True),
    _bel("Samsun",         "https://www.samsun.bel.tr/haberler",                True),
    _bel("Şanlıurfa",      "https://www.sanliurfa.bel.tr/haberler",             True),
    _bel("Tekirdağ",       "https://www.tekirdag.bel.tr/haberler",              True),
    _bel("Trabzon",        "https://www.trabzon.bel.tr/haberler",               True),
    _bel("Van",            "https://www.van.bel.tr/haberler",                   True),
]

# ══════════════════════════════════════════════════════════════════════════════
# 2) BELEDİYELER — 51 İl (büyükşehir olmayan)
# ══════════════════════════════════════════════════════════════════════════════
IL_BELEDIYELER = [
    _bel("Adıyaman",       "https://www.adiyaman.bel.tr/haberler"),
    _bel("Afyonkarahisar", "https://www.afyon.bel.tr/haberler"),
    _bel("Ağrı",           "https://www.agri.bel.tr/haberler"),
    _bel("Amasya",         "https://www.amasya.bel.tr/haberler"),
    _bel("Ardahan",        "https://www.ardahan.bel.tr/haberler"),
    _bel("Artvin",         "https://www.artvin.bel.tr/haberler"),
    _bel("Bartın",         "https://www.bartin.bel.tr/haberler"),
    _bel("Batman",         "https://www.batman.bel.tr/haberler"),
    _bel("Bayburt",        "https://www.bayburt.bel.tr/haberler"),
    _bel("Bilecik",        "https://www.bilecik.bel.tr/haberler"),
    _bel("Bingöl",         "https://www.bingol.bel.tr/haberler"),
    _bel("Bitlis",         "https://www.bitlis.bel.tr/haberler"),
    _bel("Bolu",           "https://www.bolu.bel.tr/haberler"),
    _bel("Burdur",         "https://burdur.bel.tr/category/haberler/"),
    _bel("Çanakkale",      "https://www.canakkale.bel.tr/haberler"),
    _bel("Çankırı",        "https://www.cankiri.bel.tr/haberler"),
    _bel("Çorum",          "https://www.corum.bel.tr/haberler"),
    _bel("Düzce",          "https://www.duzce.bel.tr/haberler"),
    _bel("Edirne",         "https://www.edirne.bel.tr/gundem"),
    _bel("Elazığ",         "https://www.elazig.bel.tr/haberler"),
    _bel("Erzincan",       "https://www.erzincan.bel.tr/haberler"),
    _bel("Giresun",        "https://www.giresun.bel.tr/haberler"),
    _bel("Gümüşhane",      "https://www.gumushane.bel.tr/haberler"),
    _bel("Hakkari",        "https://www.hakkari.bel.tr/haberler"),
    _bel("Iğdır",          "https://www.igdir.bel.tr/haberler"),
    _bel("Isparta",        "https://www.isparta.bel.tr/haberler"),
    _bel("Karabük",        "https://www.karabuk.bel.tr/haberler"),
    _bel("Karaman",        "https://www.karaman.bel.tr/haberler"),
    _bel("Kars",           "https://www.kars.bel.tr/haberler"),
    _bel("Kastamonu",      "https://www.kastamonu.bel.tr/haberler"),
    _bel("Kilis",          "https://www.kilis.bel.tr/haberler"),
    _bel("Kırıkkale",      "https://www.kirikkale.bel.tr/haberler"),
    _bel("Kırklareli",     "https://www.kirklareli.bel.tr/haberler"),
    _bel("Kırşehir",       "https://www.kirsehir.bel.tr/haberler"),
    _bel("Kütahya",        "https://www.kutahya.bel.tr/haberler"),
    _bel("Muş",            "https://www.mus.bel.tr/haberler"),
    _bel("Nevşehir",       "https://www.nevsehir.bel.tr/haberler"),
    _bel("Niğde",          "https://www.nigde.bel.tr/haberler"),
    _bel("Osmaniye",       "https://www.osmaniye.bel.tr/haberler"),
    _bel("Rize",           "https://www.rize.bel.tr/haberler"),
    _bel("Siirt",          "https://www.siirt.bel.tr/haberler"),
    _bel("Sinop",          "https://www.sinop.bel.tr/haberler"),
    _bel("Sivas",          "https://www.sivas.bel.tr/haberler"),
    _bel("Şırnak",         "https://www.sirnak.bel.tr/haberler"),
    _bel("Tokat",          "https://www.tokat.bel.tr/haberler"),
    _bel("Tunceli",        "https://www.tunceli.bel.tr/haberler"),
    _bel("Uşak",           "https://www.usak.bel.tr/haberler"),
    _bel("Yalova",         "https://www.yalova.bel.tr/haberler"),
    _bel("Yozgat",         "https://www.yozgat.bel.tr/haberler"),
    _bel("Aksaray",        "https://www.aksaray.bel.tr/Haberler.aspx"),
    _bel("Zonguldak",      "https://www.zonguldak.bel.tr/haberler"),
]

# ══════════════════════════════════════════════════════════════════════════════
# 3) BAKANLIKLAR (17 adet)
# ══════════════════════════════════════════════════════════════════════════════
BAKANLIKLAR = [
    _gov("Adalet Bakanlığı",
         "bakanlık",
         "https://www.adalet.gov.tr/haberler"),
    _gov("Aile ve Sosyal Hizmetler Bakanlığı",
         "bakanlık",
         "https://www.aile.gov.tr/haberler"),
    _gov("Çalışma ve Sosyal Güvenlik Bakanlığı",
         "bakanlık",
         "https://www.csgb.gov.tr/haberler"),
    _gov("Çevre, Şehircilik ve İklim Değişikliği Bakanlığı",
         "bakanlık",
         "https://www.csb.gov.tr/haberler"),
    _gov("Dışişleri Bakanlığı",
         "bakanlık",
         "https://www.mfa.gov.tr/haberler.tr.mfa"),
    _gov("Enerji ve Tabii Kaynaklar Bakanlığı",
         "bakanlık",
         "https://www.enerji.gov.tr/haberler"),
    _gov("Gençlik ve Spor Bakanlığı",
         "bakanlık",
         "https://www.gsb.gov.tr/haberler"),
    _gov("Hazine ve Maliye Bakanlığı",
         "bakanlık",
         "https://www.hmb.gov.tr/haberler"),
    _gov("İçişleri Bakanlığı",
         "bakanlık",
         "https://www.icisleri.gov.tr/haberler"),
    _gov("Kültür ve Turizm Bakanlığı",
         "bakanlık",
         "https://www.ktb.gov.tr/haberler"),
    _gov("Milli Eğitim Bakanlığı",
         "bakanlık",
         "https://www.meb.gov.tr/haberler/haberler.asp"),
    _gov("Milli Savunma Bakanlığı",
         "bakanlık",
         "https://www.msb.gov.tr/haberler"),
    _gov("Sağlık Bakanlığı",
         "bakanlık",
         "https://www.saglik.gov.tr/haberler"),
    _gov("Sanayi ve Teknoloji Bakanlığı",
         "bakanlık",
         "https://www.sanayi.gov.tr/haberler"),
    _gov("Tarım ve Orman Bakanlığı",
         "bakanlık",
         "https://www.tarimorman.gov.tr/haberler"),
    _gov("Ticaret Bakanlığı",
         "bakanlık",
         "https://www.ticaret.gov.tr/haberler"),
    _gov("Ulaştırma ve Altyapı Bakanlığı",
         "bakanlık",
         "https://www.uab.gov.tr/haberler"),
]

# ══════════════════════════════════════════════════════════════════════════════
# 4) CUMHURBAŞKANLIĞI / TBMM / YÜKSEK YARGI
# ══════════════════════════════════════════════════════════════════════════════
CUMHURBASKANLIGI = [
    _gov("Cumhurbaşkanlığı",
         "cumhurbaskanligi",
         "https://www.tccb.gov.tr/haberler"),
    _gov("TBMM",
         "cumhurbaskanligi",
         "https://www.tbmm.gov.tr/haberler"),
    _gov("Anayasa Mahkemesi",
         "cumhurbaskanligi",
         "https://www.anayasa.gov.tr/tr/haberler"),
    _gov("Danıştay",
         "cumhurbaskanligi",
         "https://www.danistay.gov.tr/haberler"),
    _gov("Yargıtay",
         "cumhurbaskanligi",
         "https://www.yargitay.gov.tr/haberler"),
    _gov("Sayıştay",
         "cumhurbaskanligi",
         "https://www.sayistay.gov.tr/tr/haberler"),
    _gov("Strateji ve Bütçe Başkanlığı",
         "cumhurbaskanligi",
         "https://www.sbb.gov.tr/haberler"),
    _gov("Cumhurbaşkanlığı İletişim Başkanlığı",
         "cumhurbaskanligi",
         "https://www.iletisim.gov.tr/turkce/haberler"),
    _gov("Diyanet İşleri Başkanlığı",
         "cumhurbaskanligi",
         "https://www.diyanet.gov.tr/tr-TR/Kurumsal/Detay/haberler"),
]

# ══════════════════════════════════════════════════════════════════════════════
# 5) DEVLET KURUMLARI
# ══════════════════════════════════════════════════════════════════════════════
DEVLET_KURUMLARI = [
    # Ekonomi / Finans
    _gov("TCMB — Merkez Bankası",
         "kurum",
         "https://www.tcmb.gov.tr/wps/wcm/connect/tr/tcmb+tr/main+menu/duyurular/basin+duyurulari"),
    _gov("BDDK",
         "kurum",
         "https://www.bddk.org.tr/Duyuru"),
    _gov("SPK",
         "kurum",
         "https://spk.gov.tr/duyurular"),
    _gov("EPDK",
         "kurum",
         "https://www.epdk.gov.tr/Detay/Icerik/3-0-24/haberler"),
    _gov("Hazine Müsteşarlığı / Kamu Finansmanı Genel Müdürlüğü",
         "kurum",
         "https://www.hmb.gov.tr/duyurular"),
    _gov("KOSGEB",
         "kurum",
         "https://www.kosgeb.gov.tr"),
    _gov("TOBB",
         "kurum",
         "https://www.tobb.org.tr/Sayfalar/AnaSayfa.php"),

    # Sosyal Güvenlik / İstihdam
    _gov("SGK — Sosyal Güvenlik Kurumu",
         "kurum",
         "https://www.sgk.gov.tr/Haber"),
    _gov("İŞKUR",
         "kurum",
         "https://www.iskur.gov.tr/haberler"),

    # Altyapı / Ulaşım / İletişim
    _gov("KGM — Karayolları",
         "kurum",
         "https://www.kgm.gov.tr"),
    _gov("DSİ — Devlet Su İşleri",
         "kurum",
         "https://www.dsi.gov.tr/haberler"),
    _gov("PTT",
         "kurum",
         "https://www.ptt.gov.tr/duyurular"),
    _gov("TÜRKSAT",
         "kurum",
         "https://www.turksat.com.tr/tr"),
    _gov("BTK — Bilgi Teknolojileri Kurumu",
         "kurum",
         "https://www.btk.gov.tr/haberler"),
    _gov("BOTAŞ",
         "kurum",
         "https://www.botas.gov.tr/haberler"),
    _gov("TEİAŞ",
         "kurum",
         "https://www.teias.gov.tr/haberler"),
    _gov("TEDAŞ",
         "kurum",
         "https://www.tedas.gov.tr"),
    _gov("DHMİ — Devlet Hava Meydanları",
         "kurum",
         "https://www.dhmi.gov.tr"),
    _gov("TCDD — Türkiye Cumhuriyeti Devlet Demiryolları",
         "kurum",
         "https://www.tcdd.gov.tr/haberler"),

    # Konut / Kentsel Dönüşüm
    _gov("TOKİ",
         "kurum",
         "https://www.toki.gov.tr/haberler"),

    # Bilim / Teknoloji / Eğitim
    _gov("TÜBİTAK",
         "kurum",
         "https://www.tubitak.gov.tr/tr/haberler"),
    _gov("TÜİK — Türkiye İstatistik Kurumu",
         "kurum",
         "https://www.tuik.gov.tr"),
    _gov("YÖK — Yükseköğretim Kurulu",
         "kurum",
         "https://www.yok.gov.tr/Sayfalar/Haberler/tum-haberler.aspx"),
    _gov("ÖSYM",
         "kurum",
         "https://www.osym.gov.tr/TR,8797/duyurular.html"),

    # Güvenlik / Afet
    _gov("AFAD",
         "kurum",
         "https://www.afad.gov.tr/haberler"),
    _gov("Emniyet Genel Müdürlüğü",
         "kurum",
         "https://www.egm.gov.tr/haberler"),
    _gov("Jandarma Genel Komutanlığı",
         "kurum",
         "https://www.jandarma.gov.tr/haberler"),

    # Medya / İletişim
    _gov("TRT",
         "kurum",
         "https://www.trthaber.com/haber/turkiye/"),
    _gov("Anadolu Ajansı",
         "kurum",
         "https://www.aa.com.tr/tr/gundem"),
    _gov("RTÜK",
         "kurum",
         "https://www.rtuk.gov.tr/duyurular/3786"),

    # Sağlık
    _gov("Türkiye İlaç ve Tıbbi Cihaz Kurumu (TİTCK)",
         "kurum",
         "https://www.titck.gov.tr/duyuru"),
    _gov("Halk Sağlığı Genel Müdürlüğü",
         "kurum",
         "https://hsgm.saglik.gov.tr/tr/haberler"),

    # Tarım / Çevre
    _gov("TARSİM",
         "kurum",
         "https://www.tarsim.gov.tr"),
    _gov("Orman Genel Müdürlüğü",
         "kurum",
         "https://www.ogm.gov.tr/tr/haberler"),

    # Gümrük / Ticaret
    _gov("Ticaret Bakanlığı — Gümrükler Genel Müdürlüğü",
         "kurum",
         "https://ggm.ticaret.gov.tr/haberler"),
]

# ══════════════════════════════════════════════════════════════════════════════
# MASTER LİSTE
# ══════════════════════════════════════════════════════════════════════════════
TUM_KURUMLAR = (
    BUYUKSEHIRLER
    + IL_BELEDIYELER
    + BAKANLIKLAR
    + CUMHURBASKANLIGI
    + DEVLET_KURUMLARI
)

# Eski isim uyumluluğu (scraper.py import eder)
BELEDIYELER = TUM_KURUMLAR


if __name__ == "__main__":
    cats = {}
    for k in TUM_KURUMLAR:
        cats.setdefault(k["kategori"], []).append(k["ad"])
    for cat, items in cats.items():
        print(f"\n[{cat.upper()}] ({len(items)} kurum)")
        for it in items:
            print(f"  - {it}")
    print(f"\nToplam: {len(TUM_KURUMLAR)} kaynak")
