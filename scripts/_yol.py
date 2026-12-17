"""Betiklerin ortak başlangıcı: app/ klasörünü yola ekler, .env'i yükler, UTF-8 çıktı."""
import os
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(KOK, 'app'))
import ortam  # noqa: E402

ortam.utf8_cikti()
ortam.env_yukle()
