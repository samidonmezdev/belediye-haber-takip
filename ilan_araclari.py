#!/usr/bin/env python3
"""
Tüm scraper'lar için ortak araçlar: SQLite, DeepSeek API, Dosya Kaydetme ve Metin İşleme.
"""

import json
import mimetypes
import os
import re
import sqlite3
import subprocess
import tempfile
import hashlib
from datetime import datetime
from pathlib import Path
import requests
from groq import Groq

DB_PATH = Path(__file__).with_name("ilanlar.db")
DETAY_KLASORU = Path(__file__).parent / "detaylar"

GROQ_MODEL = "qwen/qwen3.8-27b"
DEEPSEEK_PROMPT = """
Aşağıdaki kamu iş ilanını bir yazılım mühendisi adayı gözüyle incele ve SADECE geçerli bir JSON objesi döndür. 
JSON dışında hiçbir açıklama veya markdown backtick (```json) ekleme.

Çıktı formatı:
{
  "kurum": "Kurum Adı",
  "pozisyon": "Pozisyon Unvanı",
  "basvuru_sekli": "Başvurunun nereden/nasıl yapılacağı",
  "basvuru_baslangic": "YYYY-MM-DD",
  "basvuru_bitis": "YYYY-MM-DD",
  "takvim_etkinlikleri": [],
  "aranan_nitelikler": {
    "egitim": "",
    "teknik_beceriler": [],
    "tecrube_ve_diger": ""
  },
  "ucret_ve_kadro": "",
  "yazilim_muhendisi_uygunlugu": {
    "puan": 1,
    "gerekce": ""
  }
}
"""

def db_hazirla():
    DETAY_KLASORU.mkdir(exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ilanlar (
                id TEXT PRIMARY KEY,
                ilan_kodu TEXT UNIQUE,
                kurum TEXT,
                baslik TEXT,
                tarih TEXT,
                url TEXT,
                dosya_yolu TEXT,
                eslesme_durumu INTEGER DEFAULT 0,
                deepseek_raporu TEXT,
                eklenme_tarihi TEXT
            )
        """)
        conn.commit()

def ilan_kodu_uret(kurum: str, baslik: str, tarih: str) -> str:
    ham_veri = f"{kurum.strip()}|{baslik.strip()}|{tarih.strip()}"
    return hashlib.md5(ham_veri.encode("utf-8")).hexdigest()

def db_ilan_getir(ilan_kodu: str):
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, dosya_yolu, deepseek_raporu FROM ilanlar WHERE ilan_kodu = ?", (ilan_kodu,)
        )
        return cursor.fetchone()

def db_ilan_kaydet_veya_guncelle(ilan_uuid: str, ilan_kodu: str, kurum: str, baslik: str, tarih: str, url: str,
                                 dosya_yolu: str, eslesme_durumu: int, deepseek_raporu: str = None):
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO ilanlar (id, ilan_kodu, kurum, baslik, tarih, url, dosya_yolu, eslesme_durumu, deepseek_raporu, eklenme_tarihi)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ilan_kodu) DO UPDATE SET
                kurum=excluded.kurum,
                baslik=excluded.baslik,
                tarih=excluded.tarih,
                url=excluded.url,
                dosya_yolu=COALESCE(excluded.dosya_yolu, ilanlar.dosya_yolu),
                eslesme_durumu=excluded.eslesme_durumu,
                deepseek_raporu=COALESCE(excluded.deepseek_raporu, ilanlar.deepseek_raporu)
        """, (ilan_uuid, ilan_kodu, kurum, baslik, tarih, url, dosya_yolu, eslesme_durumu, deepseek_raporu,
              datetime.now().isoformat()))
        conn.commit()

def uzanti_belirle(content_type: str, icerik: bytes) -> str:
    if icerik.startswith(b"%PDF-"):
        return ".pdf"
    if content_type:
        mime = content_type.split(";")[0].strip().lower()
        uzanti = mimetypes.guess_extension(mime)
        if uzanti:
            return ".html" if uzanti in [".htm", ".html"] else uzanti
    return ".txt"

def detay_dosyaya_kaydet(ilan_uuid: str, icerik: bytes, content_type: str) -> tuple[str, str]:
    uzanti = uzanti_belirle(content_type, icerik)
    dosya_adi = f"{ilan_uuid}{uzanti}"
    dosya_yolu = DETAY_KLASORU / dosya_adi
    dosya_yolu.write_bytes(icerik)

    dosya_yolu_rel = str(dosya_yolu.relative_to(Path(__file__).parent))

    if uzanti == ".pdf":
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(icerik)
            f.flush()
            p = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, text=True)
            metin = p.stdout
    else:
        metin = icerik.decode("utf-8", errors="ignore")
        metin = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", metin, flags=re.S | re.I)
        metin = re.sub(r"<[^>]+>", " ", metin)

    return dosya_yolu_rel, metin

def _clean_llm_output(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def deepseek_rapor(metin: str, baslik: str) -> dict:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    user_content = f"İlan başlığı: {baslik}\n\nİlan metni:\n{metin[:12000]}"
    groq_err = None
    if api_key:
        try:
            client = Groq(api_key=api_key)
            completion = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[
                    {"role": "system", "content": DEEPSEEK_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                temperature=0.6,
                max_completion_tokens=2048,
                top_p=0.95,
                reasoning_effort="default",
                stream=True,
                stop=None,
            )
            chunks = []
            for chunk in completion:
                piece = chunk.choices[0].delta.content or ""
                print(piece, end="")
                chunks.append(piece)
            print()
            icerik = _clean_llm_output("".join(chunks))
            return json.loads(icerik)
        except Exception as exc:
            groq_err = exc

    ds_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if ds_key:
        try:
            r = requests.post(
                "https://api.deepseek.com/chat/completions",
                headers={"Authorization": f"Bearer {ds_key}", "Content-Type": "application/json"},
                json={
                    "model": "deepseek-chat",
                    "messages": [
                        {"role": "system", "content": DEEPSEEK_PROMPT},
                        {"role": "user", "content": user_content},
                    ],
                    "temperature": 0.4,
                    "response_format": {"type": "json_object"},
                },
                timeout=60,
            )
            r.raise_for_status()
            raw = r.json()["choices"][0]["message"]["content"]
            return json.loads(_clean_llm_output(raw))
        except Exception as ds_err:
            if groq_err is not None:
                return {"hata": f"Groq hatası: {groq_err} | DeepSeek hatası: {ds_err}"}
            return {"hata": f"DeepSeek hatası: {ds_err}"}

    if groq_err is not None:
        return {"hata": f"Groq hatası: {groq_err}"}
    return {"hata": "GROQ_API_KEY veya DEEPSEEK_API_KEY ortam değişkeni tanımlı değil."}

def tr_kucult(s: str) -> str:
    return s.translate(str.maketrans("Iİ", "ıi")).lower()

def haric_mi(kurum: str, baslik: str, metin: str, haric_kelimeler: list) -> bool:
    hedef = tr_kucult(f"{kurum} {baslik} {metin[:3000]}")
    return any(tr_kucult(k) in hedef for k in haric_kelimeler)

def eslesme_baglamlari(metin: str, kelimeler: list, genislik=90) -> list:
    duz = re.sub(r"\s+", " ", metin)
    kucuk = tr_kucult(duz)
    bulgular = []
    for kelime in kelimeler:
        for m in re.finditer(re.escape(tr_kucult(kelime)), kucuk):
            a, b = max(0, m.start() - genislik), m.end() + genislik
            bulgular.append("…" + duz[a:b].strip() + "…")
    return list(dict.fromkeys(bulgular))[:5]
