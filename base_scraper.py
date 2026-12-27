#!/usr/bin/env python3
"""
Tüm Scraper sınıflarının türetileceği Temel (Base) Sınıf.
"""

from abc import ABC, abstractmethod
import requests

class BaseScraper(ABC):
    def __init__(self, base_url: str, headers: dict = None):
        self.base_url = base_url
        self.session = requests.Session()
        if headers:
            self.session.headers.update(headers)

    @abstractmethod
    def ilanlari_listele(self) -> list:
        """
        Sitedeki ilanları tarar.
        Döndürülmesi gereken format:
        [ (site_kodu, kurum, baslik, tarih), ... ]
        """
        pass

    @abstractmethod
    def detay_indir(self, site_kodu: str) -> tuple[bytes, str]:
        """
        İlanın detay sayfasını veya belgesini indirir.
        Döndürülmesi gereken format: (icerik_bytes, content_type)
        """
        pass
