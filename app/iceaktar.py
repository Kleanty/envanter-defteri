"""CSV'den ürün aktarma. Excel'in Türkçe CSV'leri (ayraç ';', kodlama UTF-8 ya da Windows-1254) okunur.
Satır satır çalışır: hatalı satır atlanır ve nedeni söylenir, doğru satırlar yazılır."""
import csv
import io
import re

import stok

BASLIK = {
    'name': ['ad', 'urun adi', 'urun', 'adi', 'name', 'parca adi', 'aciklama'],
    'sku': ['kod', 'stok kodu', 'sku', 'urun kodu', 'parca no', 'parca kodu'],
    'brand': ['marka', 'brand'],
    'barkod': ['barkod', 'ean', 'ean13', 'barcode'],
    'oem': ['oem', 'oem no', 'oem kodu'],
    'mpn': ['mpn', 'uretici kodu', 'uretici no'],
    'muadil': ['muadil', 'muadil kodlar', 'esdeger'],
    'buy': ['alis', 'alis fiyati', 'maliyet', 'alis fiyat'],
    'sell': ['satis', 'satis fiyati', 'fiyat', 'satis fiyat'],
    'tax': ['kdv', 'kdv orani', 'kdv %'],
    'qty': ['miktar', 'stok', 'adet', 'bakiye'],
    'konum': ['konum', 'raf', 'depo'],
    'min': ['min', 'alt sinir', 'minimum', 'kritik'],
}
ALAN_ADI = {'name': 'Ad', 'sku': 'Kod', 'brand': 'Marka', 'barkod': 'Barkod', 'oem': 'OEM', 'mpn': 'MPN', 'muadil': 'Muadil',
            'buy': 'Alış', 'sell': 'Satış', 'tax': 'KDV', 'qty': 'Miktar', 'konum': 'Konum', 'min': 'Alt sınır'}
ORNEK = ('Ad;Kod;Marka;Barkod;OEM;Alış;Satış;KDV;Miktar;Konum;Alt sınır\r\n'
         'Ön fren balatası;BAL-001;Bosch;8690000000012;04465-02220;100,00;180,00;20;10;A01;2\r\n'
         'Yağ filtresi;FLT-010;Mann;;;45,50;90,00;20;25;A02;5\r\n')


def metni_coz(veri):
    """Bayt → metin: BOM'lu/BOM'suz UTF-8, olmazsa Windows-1254 (Excel Türkçe)."""
    if isinstance(veri, str):
        return veri
    try:
        return veri.decode('utf-8-sig')
    except UnicodeDecodeError:
        return veri.decode('cp1254', errors='replace')


def _n(s):
    return stok.arama_norm(re.sub(r'\s+', ' ', str(s or '').strip()))


def para(s):
    s = str(s or '').strip().replace(' ', '').replace('₺', '').replace('TL', '')
    if not s:
        return 0
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    elif s.count('.') > 1:
        s = s.replace('.', '')
    if not re.fullmatch(r'\d+(\.\d{1,2})?', s):
        raise stok.StokHatasi('para anlaşılamadı: %s' % s)
    return int(round(float(s) * 100))


def miktar(s):
    s = str(s or '').strip().replace(' ', '')
    if not s:
        return 0
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    if not re.fullmatch(r'\d+(\.\d{1,3})?', s):
        raise stok.StokHatasi('miktar anlaşılamadı: %s' % s)
    return int(round(float(s) * 1000))


def oku(metin):
    """-> (satirlar, bilinmeyen_basliklar). Satır: {'no': dosyadaki satır, 'v': {alan: metin}}."""
    metin = metni_coz(metin)
    if not metin.strip():
        raise stok.StokHatasi('Dosya boş.')
    ornek = metin[:4096]
    ayrac = max(';,\t', key=ornek.count) if any(a in ornek for a in ';,\t') else ';'
    okuyucu = csv.reader(io.StringIO(metin), delimiter=ayrac)
    satirlar = list(okuyucu)
    if len(satirlar) < 2:
        raise stok.StokHatasi('Dosyada başlık satırı ve en az bir ürün satırı olmalı.')
    ust = satirlar[0]
    esle, bilinmeyen = {}, []
    for i, h in enumerate(ust):
        hn = _n(h)
        alan = next((a for a, l in BASLIK.items() if hn in l), None)
        if alan and alan not in esle.values():
            esle[i] = alan
        elif hn:
            bilinmeyen.append(h.strip())
    if 'name' not in esle.values():
        raise stok.StokHatasi('«Ad» sütunu bulunamadı. İlk satır başlık olmalı (örnek dosyaya bakın).')
    cikti = []
    for no, s in enumerate(satirlar[1:], start=2):
        if not any(x.strip() for x in s):
            continue
        cikti.append({'no': no, 'v': {esle[i]: s[i].strip() for i in esle if i < len(s)}})
    if len(cikti) > 5000:
        raise stok.StokHatasi('Tek seferde en fazla 5000 satır aktarılır.')
    return cikti, bilinmeyen


def uygula(c, satirlar, kullanici_id, konumlar):
    """konumlar: {KOD_BUYUK: id} (stok tutulabilen konumlar). -> (eklenen, [(satir_no, hata)])"""
    eklenen, hatalar = 0, []
    tek = list(konumlar.values())[0] if len(konumlar) == 1 else None
    for s in satirlar:
        v = s['v']
        try:
            ad = v.get('name', '').strip()
            if not ad:
                raise stok.StokHatasi('ad boş')
            alis, satis = para(v.get('buy')), para(v.get('sell'))
            kdv = v.get('tax', '').strip().replace('%', '')
            kdv_bp = int(round(float(kdv.replace(',', '.')) * 100)) if kdv else 2000
            if not 0 <= kdv_bp <= 10000:
                raise stok.StokHatasi('KDV oranı geçersiz')
            adet = miktar(v.get('qty'))
            alt = miktar(v.get('min')) if v.get('min', '').strip() else None
            konum = None
            if adet:
                k = v.get('konum', '').strip()
                konum = konumlar.get(stok.norm(k)) if k else tek
                if not konum:
                    raise stok.StokHatasi('konum belli değil ya da yok: %r' % k if k else 'miktar var ama konum yazılmamış')
            with stok.islem(c):
                pid = stok.urun_ekle(c, ad, v.get('sku', '').strip() or None, v.get('brand', '').strip() or None, alis, satis, alt)
                c.execute('UPDATE products SET tax_bp=? WHERE id=?', (kdv_bp, pid))
                if v.get('barkod', '').strip():
                    b = v['barkod'].strip()
                    stok.kod_ekle(c, pid, 'ean13' if stok.ean13_gecerli(b) else 'barkod', b)
                for alan in ('oem', 'mpn', 'muadil'):
                    for kod in re.split(r'[|]', v.get(alan, '')):
                        if kod.strip():
                            stok.kod_ekle(c, pid, alan, kod.strip())
                if adet:
                    stok.hareket(c, pid, konum, adet, 'ilk_stok', kullanici_id, 'CSV aktarımı', maliyet=alis or None)
            eklenen += 1
        except (stok.StokHatasi, ValueError) as e:
            hatalar.append((s['no'], str(e)))
    return eklenen, hatalar
