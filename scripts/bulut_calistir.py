#!/usr/bin/env python3
"""Bulut (çok işletmeli) sunucusunu başlatır. Ortam değişkenleri:
  BULUT_ALANADI   (zorunlu)  ana alan adı, örn. envanter.example.com ; işletmeler firma.envanter.example.com olur
  BULUT_VERI      veri klasörü (varsayılan data/bulut)
  BULUT_HTTPS     1 (varsayılan) ya da 0   — önünde https sonlandıran Caddy varsa 1
  BULUT_PROXY     1 (varsayılan)           — X-Forwarded-* başlıklarına güven (uygulamaya yalnız Caddy erişmeli!)
  BULUT_KAYIT_ACIK  0 (varsayılan): dükkânları yalnız sen açarsın (/yonetim). 1: ana sayfada herkes kayıt olabilir
  BULUT_KAYIT_KODU  açık kayıtta davet kodu istenir
  BULUT_AZAMI     en fazla işletme sayısı (varsayılan 500)
  DINLE_ADRES / DINLE_PORT   varsayılan 127.0.0.1 / 8000 (Docker'da 0.0.0.0)"""
import os
import sys

import _yol
from _yol import KOK, ortam


def main():
    alan = os.environ.get('BULUT_ALANADI', '').strip()
    if not alan:
        print('BULUT_ALANADI gerekli (örn. envanter.example.com).'); return 2
    from bulut import Bulut
    from waitress import serve
    b = lambda k, v: os.environ.get(k, v).strip().lower() not in ('0', 'hayir', 'false', '')
    uyg = Bulut(os.environ.get('BULUT_VERI') or os.path.join(KOK, 'data', 'bulut'), alan, https=b('BULUT_HTTPS', '1'),
                proxy=b('BULUT_PROXY', '1'), kayit_kodu=os.environ.get('BULUT_KAYIT_KODU', '').strip(),
                azami=int(os.environ.get('BULUT_AZAMI', '500')), kayit_acik=b('BULUT_KAYIT_ACIK', '0'))
    adres, port = os.environ.get('DINLE_ADRES', '127.0.0.1'), int(os.environ.get('DINLE_PORT', '8000'))
    print('Envanter bulut: %s  (%s:%d)' % (alan, adres, port), flush=True)
    serve(uyg, host=adres, port=port, threads=16)
    return 0


if __name__ == '__main__':
    sys.exit(main())
