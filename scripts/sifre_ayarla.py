#!/usr/bin/env python3
"""Kullanıcı oluşturur veya şifresini değiştirir.
  python scripts/sifre_ayarla.py [kullanici]     şifre sorar (yazarken görünmez)
Kullanıcı yoksa YÖNETİCİ olarak açılır (ilk kurulumda panel şifresi böyle verilir). Uygulama açıkken de çalışır."""
import getpass
import os
import sys

import _yol
from _yol import KOK, ortam
import stok
from werkzeug.security import generate_password_hash


def main():
    ad = (sys.argv[1] if len(sys.argv) > 1 else input('Kullanıcı adı [yonetici]: ').strip() or 'yonetici')
    s1 = os.environ.get('ENVANTER_YENI_SIFRE') or getpass.getpass('Yeni şifre (en az 6 karakter): ')
    if len(s1) < 6:
        raise SystemExit('Şifre en az 6 karakter olmalı. Hiçbir şey değişmedi.')
    if not os.environ.get('ENVANTER_YENI_SIFRE') and getpass.getpass('Şifre (tekrar): ') != s1:
        raise SystemExit('Şifreler uyuşmadı. Hiçbir şey değişmedi.')
    os.makedirs(os.path.dirname(ortam.db_yolu()), exist_ok=True)
    c = stok.baglan(ortam.db_yolu())
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='users'").fetchone():
        stok.kur(c)
    h = generate_password_hash(s1)
    with stok.islem(c):
        if c.execute('SELECT 1 FROM users WHERE username=?', (ad,)).fetchone():
            c.execute('UPDATE users SET password_hash=?, active=1 WHERE username=?', (h, ad))
            print('Şifre değişti:', ad)
        else:
            c.execute('INSERT INTO users(username,password_hash,role) VALUES(?,?,?)', (ad, h, 'yonetici'))
            print('Yönetici oluşturuldu:', ad)


if __name__ == '__main__':
    main()
