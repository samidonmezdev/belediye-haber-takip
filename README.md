# Belediye & Kamu Haber / İlan Takip Sistemi

Türkiye'deki **81 il belediyesi**, **17 bakanlık**, Cumhurbaşkanlığı/TBMM ve çeşitli kamu kurumlarının haber/duyuruları ile **Resmî Gazete**, **`ilan.gov.tr`** ve **`kamuilan.sbb.gov.tr`** üzerindeki kamu iş ilanlarını toplayan, **LLM (Groq / DeepSeek)** ile analiz edip özetleyen, **FastAPI** web paneli ve statik SEO portalı üreten uçtan uca takip platformu.

---

## Temel Özellikler

- **Çok Kaynaklı Kamu Haber & İlan Tarayıcıları**
  - `scraper.py` + `belediyeler.py`: 81 belediye (30 büyükşehir + 51 il), 17 bakanlık, Cumhurbaşkanlığı/TBMM ve devlet kurumlarından eşzamanlı (`ThreadPoolExecutor`) haber/duyuru toplama.
  - `resmigazete_scraper.py`: Resmî Gazete *Çeşitli İlanlar* bölümü tarayıcısı.
  - `ilangov_scraper.py`: `ilan.gov.tr` tarayıcısı (Selenium desteği + isteğe bağlı Telegram bildirimi).
  - `sbb_scraper.py`: `kamuilan.sbb.gov.tr` özel tarayıcısı.
  - `base_scraper.py`: Tüm scraper sınıflarının türetildiği ortak soyut temel sınıf (`BaseScraper`).
- **LLM Destekli Analiz & Editoryal Pipeline**
  - `ilan_araclari.py`: İlanları yapılandırılmış JSON formatında analiz eden Groq birincil / DeepSeek yedek (fallback) entegrasyonu.
  - `editoryal.py`: Toplanan haber başlıklarını DeepSeek ile yayınlanabilirlik açısından filtreler ve yeniden yazar.
  - `yeniden_yaz.py`: İşlenmemiş haberleri haber sitesi formatında yeniden yazıp SQLite ve JSON çıktısı üretir.
- **FastAPI Web Paneli (`app.py`)**
  - `/` — İlan listeleme ve filtreleme ekranı.
  - `/ilan/{kod}` — İlan detay ve LLM analiz raporu görünümü.
  - `/ilan/{kod}/takip` — İlan takip durumu değiştirme.
  - `/takvim` ve `/takvim.ics` — Başvuru/sınav takvimi ve iCalendar (`.ics`) dışa aktarım.
  - `/arsiv` — `arsiv_listele.py` ile yıllık arşiv ve yazılım/bilişim kadro özeti.
- **Statik Portal & Görsel Üretici**
  - `site_uret.py`: `NewsArticle`, `FAQPage` ve `JobPosting` JSON-LD Schema, `sitemap.xml` ve `rss.xml` destekli statik HTML portal üreticisi.
  - `kapak_uret.py`: Pillow ile kategori bazlı 1200×675 px WebP kapak görselleri üretimi.
- **Yardımcı Araçlar**
  - `sorgula.py`: SQLite haber veritabanında terminal üzerinden hızlı arama.
  - İsteğe bağlı Telegram bildirim desteği (`ilangov_scraper.py`).

---

## Proje Yapısı

```text
belediye-haber-takip/
├── app.py                   # FastAPI web paneli (ilanlar, takvim, .ics, arşiv)
├── arsiv_listele.py         # Yıllık ilan arşivi analiz yardımcısı
├── base_scraper.py          # Ortak BaseScraper soyut sınıfı
├── belediyeler.py           # 81 belediye, bakanlık ve kurum kaynak tanımları
├── scraper.py               # Çok iş parçacıklı kamu haber tarayıcısı
├── resmigazete_scraper.py   # Resmî Gazete ilan tarayıcısı
├── ilangov_scraper.py       # ilan.gov.tr Selenium tarayıcısı + Telegram bildirimi
├── sbb_scraper.py           # kamuilan.sbb.gov.tr tarayıcısı
├── ilan_araclari.py         # SQLite, metin işleme ve Groq/DeepSeek LLM analizi
├── editoryal.py             # DeepSeek editoryal filtreleme ve yeniden yazma
├── yeniden_yaz.py           # Haber yeniden yazma motoru (SQLite + JSON)
├── kapak_uret.py            # 1200x675 WebP kapak görseli üretici
├── site_uret.py             # Statik SEO haber ve kamu ilan portalı üretici
├── sorgula.py               # Terminal haber arama aracı
├── templates/               # Jinja2 HTML şablonları (index, detay, takvim, arsiv, 404)
├── requirements.txt
├── .env.example
├── .gitignore
├── LICENSE
└── README.md
```

---

## Kurulum

```bash
# Sanal ortam oluştur ve etkinleştir
python3 -m venv .venv
source .venv/bin/activate

# Bağımlılıkları yükle
pip install -r requirements.txt

# Ortam değişkenleri dosyasını hazırla
cp .env.example .env
```

### Ortam Değişkenleri (`.env`)

| Değişken | Açıklama |
|---|---|
| `GROQ_API_KEY` | İlan analizi için birincil Groq API anahtarı (`ilan_araclari.py`). |
| `DEEPSEEK_API_KEY` | İlan analizinde yedek (fallback) ve `editoryal.py` / `yeniden_yaz.py` için DeepSeek API anahtarı. |
| `TELEGRAM_BOT_TOKEN` | İsteğe bağlı Telegram bildirim bot token'ı (`ilangov_scraper.py`). |
| `TELEGRAM_CHAT_ID` | İsteğe bağlı Telegram hedef sohbet kimliği (`ilangov_scraper.py`). |

> **Not:** `ilan_araclari.py`, önce `GROQ_API_KEY` değişkenini kullanır; tanımlı değilse veya hata alırsa otomatik olarak `DEEPSEEK_API_KEY` ile devam eder.

---

## Kullanım

### 1. Kamu Haber Tarama ve Arama

```bash
# Kurum haber/duyurularını tara (haberler.db oluşturur/günceller)
python3 scraper.py

# Terminalde hızlı arama
python3 sorgula.py
```

### 2. Kamu İlanı Tarama

```bash
python3 resmigazete_scraper.py
python3 sbb_scraper.py

# Chrome ve uyumlu WebDriver gerektirir (Selenium)
python3 ilangov_scraper.py
```

### 3. FastAPI Web Paneli

```bash
uvicorn app:app --reload --port 8000
```

Tarayıcınızda açın: `http://localhost:8000` (takvim: `/takvim`, iCalendar: `/takvim.ics`, arşiv: `/arsiv`).

### 4. Editoryal İşleme ve Statik Portal Üretimi

```bash
# Haber filtreleme ve yeniden yazma (DEEPSEEK_API_KEY gerektirir)
python3 editoryal.py
python3 yeniden_yaz.py

# Statik HTML, RSS, Sitemap ve WebP kapak görsellerini üret (public/ klasörüne)
python3 site_uret.py
```

---

## Yasal ve Etik Kullanım Notu

Bu proje yalnızca kamuya açık resmi kaynaklardan bilgi takibi yapmak üzere tasarlanmıştır. Çalıştırırken hedef sitelerin `robots.txt` ve kullanım koşullarına uyun, makul tarama hızları kullanın ve üretilen veritabanlarını/API anahtarlarını herkese açık depolarda paylaşmayın.

---

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır.
