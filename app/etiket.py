"""Etiket üretimi: tek bir 1-bit resim çizilir; önizleme ve yazıcıya giden veri AYNI resimdir.
Türkçe karakterler yazıcının kendi fontuna bağlı olmasın diye tüm etiket bitmap olarak gönderilir (TSPL BITMAP).
Not: yazıcı komutları gerçek bir TSPL yazıcıda henüz denenmedi (Xprinter XP-DT325B elde test edilmedi)."""
import io
import os
import re

import segno
from barcode.codex import Code128
from PIL import Image, ImageDraw, ImageFont

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts')

VARSAYILAN = {'etiket_en': '58', 'etiket_boy': '40', 'etiket_bosluk': '3', 'etiket_dpi': '203',
              'etiket_ters': '0', 'taban_adres': '', 'yazici_tur': 'yok', 'yazici_ad': '',
              'etiket_mod': 'yerel', 'etiket_x': '0', 'etiket_y': '0', 'etiket_yogunluk': '8'}


def _font(boyut, kalin=False):
    return ImageFont.truetype(os.path.join(FONT_DIR, 'DejaVuSans-Bold.ttf' if kalin else 'DejaVuSans.ttf'), boyut)


def qr_adresi(taban, kod):
    """Etiketteki QR içeriği: kalıcı adres. Büyük harf → QR'ın küçük 'alfanümerik' kipi (25×25)."""
    taban = (taban or '').strip().rstrip('/')
    yol = ('/K/' if kod.startswith('L') else '/P/') + kod
    return (taban + yol).upper()


def qr_matris(metin):
    q = segno.make(metin, error='L', boost_error=False)
    return [[bool(x) for x in satir] for satir in q.matrix]


def code128_modul(kod):
    return [c == '1' for c in Code128(kod).build()[0]]


def _sar(cizici, metin, font, genislik, en_cok_satir):
    kelimeler, satirlar, su = metin.split(), [], ''
    for k in kelimeler:
        dene = (su + ' ' + k).strip()
        if cizici.textlength(dene, font=font) <= genislik:
            su = dene
            continue
        if su:
            satirlar.append(su)
        while cizici.textlength(k, font=font) > genislik and len(k) > 1:   # tek başına sığmayan uzun kelime
            k = k[:-1]
        su = k
    if su:
        satirlar.append(su)
    return satirlar


def _olcek(boy_mm):
    """Tasarım 30 mm yükseklik için çizildi; daha yüksek etikette QR ve barkod büyür (en çok 1,35 kat)."""
    return max(1.0, min(float(boy_mm) / 30.0, 1.35))


def etiket_ciz(kod, baslik, alt, url, en_mm=58, boy_mm=40, dpi=203):
    """Dönüş: PIL '1' resmi (beyaz=1, siyah=0). Ölçüler mm olarak tasarlanır, noktaya çevrilir."""
    nokta = dpi / 25.4
    px = lambda mm: int(round(mm * nokta))
    W, H = px(en_mm), px(boy_mm)
    r = Image.new('1', (W, H), 1)
    d = ImageDraw.Draw(r)
    ol = _olcek(boy_mm)
    Q = 12.5 * ol
    # QR
    mat = qr_matris(url)
    n = len(mat)
    mod = max(2, int(px(Q) // n))
    qx, qy = px(2.5), px(2.5)
    for y, satir in enumerate(mat):
        for x, v in enumerate(satir):
            if v:
                d.rectangle([qx + x * mod, qy + y * mod, qx + (x + 1) * mod - 1, qy + (y + 1) * mod - 1], fill=0)
    qr_sag = qx + n * mod
    # ad: QR'ın sağında, en çok 3 satır, sığana kadar küçülür
    nx = max(qr_sag + px(1.5), px(17))
    gen = W - nx - px(2.5)                      # sağ kenar boşluğu = sol (2,5 mm): içerik ortalı
    secilen = None
    for boyut in range(px(4.0), px(2.2) - 1, -1):
        f = _font(boyut, True)
        s = _sar(d, baslik, f, gen, 3)
        if len(s) <= 3:
            secilen = (f, s)
            break
    if secilen is None:
        f = _font(px(2.2), True)
        s = _sar(d, baslik, f, gen, 3)[:3]
        if s:
            while d.textlength(s[-1] + '…', font=f) > gen and len(s[-1]) > 1:
                s[-1] = s[-1][:-1]
            s[-1] += '…'
        secilen = (f, s)
    f, satirlar = secilen
    y = px(2.5)
    for s in satirlar:
        d.text((nx, y), s, font=f, fill=0)
        y += int(f.size * 1.18)
    # Code 128: en az 2 nokta modül, iki yanda 10 modül sessiz bölge
    bm = code128_modul(kod)
    X = max(2, int(round(0.25 * nokta)))
    gen_bar = len(bm) * X
    bx = max(px(2.5), (W - gen_bar) // 2)
    by, bh = px(5 + Q), px(7 * ol)
    if bx + gen_bar > W - px(1):
        raise ValueError('Etiket Code 128 için çok dar.')
    for i, v in enumerate(bm):
        if v:
            d.rectangle([bx + i * X, by, bx + (i + 1) * X - 1, by + bh - 1], fill=0)
    # alt yazı (insan okur kod)
    fa = _font(px(2.6))
    ty = by + bh + px(0.6)
    metin = alt or kod
    while d.textlength(metin, font=fa) > W - px(4) and len(metin) > 3:
        metin = metin[:-2]
    d.text(((W - d.textlength(metin, font=fa)) / 2, ty), metin, font=fa, fill=0)
    return r


def png(resim, olcek=2):
    b = io.BytesIO()
    resim.resize((resim.width * olcek, resim.height * olcek), Image.NEAREST).convert('L').save(b, 'PNG')
    return b.getvalue()


def tspl(resim, en_mm, boy_mm, bosluk_mm, adet=1, ters=False):
    """TSPL: SIZE/GAP/CLS/BITMAP/PRINT. BITMAP verisinde 0 = siyah nokta varsayımı; 'ters' ile çevrilebilir."""
    if resim.width % 8:
        yeni = Image.new('1', (resim.width + 8 - resim.width % 8, resim.height), 1)
        yeni.paste(resim, (0, 0))
        resim = yeni
    veri = resim.tobytes()
    if ters:
        veri = bytes(b ^ 0xFF for b in veri)
    ust = ('SIZE %s mm,%s mm\r\nGAP %s mm,0 mm\r\nDIRECTION 1\r\nCLS\r\nBITMAP 0,0,%d,%d,0,'
           % (en_mm, boy_mm, bosluk_mm, resim.width // 8, resim.height)).encode('ascii')
    return ust + veri + ('\r\nPRINT %d,1\r\n' % adet).encode('ascii')


_TR = str.maketrans('ÇĞİıÖŞÜçğöşüÂÎÛâîû', 'CGIiOSUcgosuAIUaiu')


def ascii_ad(s, uzun=60):
    """Yazıcının kendi yazı tipleri Türkçe karakter bilmez (Servis Defteri de böyle yapıyor): ASCII'ye çevrilir."""
    s = str(s or '').translate(_TR)
    return re.sub(r'[^A-Za-z0-9 .:/+()%,\-]', '', s)[:uzun].strip()


# TSPL yerleşik yazı tipleri (203 dpi): numara -> (karakter genişliği, yükseklik) nokta
YAZI = {'3': (16, 24), '2': (12, 20), '1': (8, 12)}


def tspl_yerel(kod, baslik, alt, url, en_mm=58, boy_mm=40, bosluk=3, dpi=203, adet=1, xo=0, yo=0, yogunluk=8):
    """Yazıcının kendi QRCODE/BARCODE/TEXT komutları (Servis Defteri'nde donanımda çalışan yol).
    QR sürümünü yazıcı seçer; en kötü durum (29×29) hesaba katılır ki taşmasın."""
    en_mm, boy_mm, bosluk, dpi = float(en_mm), float(boy_mm), float(bosluk), int(dpi)
    g = lambda x: ('%g' % x)
    nokta = dpi / 25.4
    px = lambda mm: int(round(mm * nokta))
    W = px(en_mm)
    k = []
    k += ['SIZE %s mm,%s mm' % (g(en_mm), g(boy_mm)), 'GAP %s mm,0 mm' % g(bosluk), 'DIRECTION 1', 'REFERENCE 0,0',
          'DENSITY %d' % min(max(int(yogunluk), 1), 15), 'SPEED 4', 'CLS']
    ol = _olcek(boy_mm)
    Q = 12.5 * ol
    hucre = max(2, px(Q) // 29)
    url_t = re.sub(r'[^\x21-\x7e]|"', '', url)
    k.append('QRCODE %d,%d,L,%d,A,0,"%s"' % (px(2.5) + xo, px(2.5) + yo, hucre, url_t))
    nx = max(px(2.5) + 29 * hucre + px(1.5), px(17))
    gen = W - nx - px(2.5)
    ad = ascii_ad(baslik)
    for f in ('3', '2', '1'):
        cw, ch = YAZI[f]
        satirlar = _sar_basit(ad, gen // cw)
        if len(satirlar) <= 3:
            break
    satirlar = satirlar[:3]
    cw, ch = YAZI[f]
    y = px(2.5)
    for s in satirlar:
        k.append('TEXT %d,%d,"%s",0,1,1,"%s"' % (nx + xo, y + yo, f, s))
        y += ch + 4
    bm = code128_modul(kod)
    X = max(2, int(round(0.25 * nokta)))
    bx = max(px(2.5), (W - len(bm) * X) // 2)
    k.append('BARCODE %d,%d,"128",%d,0,0,%d,%d,"%s"' % (bx + xo, px(5 + Q) + yo, px(7 * ol), X, X, kod))
    at = ascii_ad(alt or kod, 24)
    k.append('TEXT %d,%d,"2",0,1,1,"%s"' % (max((W - len(at) * 12) // 2, 0) + xo, px(5 + Q) + px(7 * ol) + px(0.8) + yo, at))
    k.append('PRINT 1,%d' % adet)
    return ('\r\n'.join(k) + '\r\n').encode('ascii', 'replace')


def _sar_basit(metin, kolon):
    """Sabit genişlikli yazı tipinde kelime sararak satırlara böler; sığmayan uzun kelime kesilir."""
    kolon = max(kolon, 4)
    satirlar, su = [], ''
    for kel in metin.split():
        kel = kel[:kolon]
        dene = (su + ' ' + kel).strip()
        if len(dene) <= kolon:
            su = dene
        else:
            satirlar.append(su)
            su = kel
    if su:
        satirlar.append(su)
    return satirlar or ['']
