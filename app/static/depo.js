/* Telefon tarama sayfası: kamerayla QR/barkod okuma, yerel katalogla ürün bulma, ağ yokken işlemleri biriktirme.
   Katalog ve kuyruk IndexedDB'de durur; işlemler her biri kendi anahtarıyla sunucuya gönderilir (iki kez işlenmez). */
(() => {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const TRK = { 'İ': 'i', 'I': 'i', 'ı': 'i', 'ç': 'c', 'Ç': 'c', 'ş': 's', 'Ş': 's', 'ğ': 'g', 'Ğ': 'g', 'ö': 'o', 'Ö': 'o', 'ü': 'u', 'Ü': 'u' };
  const aramaNorm = (s) => String(s || '').replace(/[İIıçÇşŞğĞöÖüÜ]/g, (c) => TRK[c]).toLowerCase();
  const norm = (s) => String(s || '').replace(/İ|ı/g, 'I').toUpperCase().replace(/[\s-]/g, '');   // sunucudaki stok.norm ile aynı
  const miktarYaz = (m) => (m / 1000).toLocaleString('tr-TR', { maximumFractionDigits: 3 });
  const miktarOku = (s) => {
    s = String(s || '').trim().replace(/\s/g, '');
    if (s.includes(',')) s = s.replace(/\./g, '').replace(',', '.');
    if (!/^\d+(\.\d{1,3})?$/.test(s)) return null;
    const m = Math.round(parseFloat(s) * 1000);
    return m > 0 ? m : null;
  };
  const kacis = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // ------------------------------------------------------------- IndexedDB (katalog + kuyruk)
  let dbp;
  const idb = () => dbp || (dbp = new Promise((ok, hata) => {
    const r = indexedDB.open('envanter', 1);
    r.onupgradeneeded = () => { r.result.createObjectStore('meta'); r.result.createObjectStore('kuyruk', { keyPath: 'anahtar' }); };
    r.onsuccess = () => ok(r.result); r.onerror = () => hata(r.error);
  }));
  const tx = async (depo, kip, f) => { const d = await idb(); return new Promise((ok, hata) => { const t = d.transaction(depo, kip); const r = f(t.objectStore(depo)); t.oncomplete = () => ok(r && r.result); t.onerror = () => hata(t.error); }); };
  const metaOku = (k) => tx('meta', 'readonly', (s) => s.get(k));
  const metaYaz = (k, v) => tx('meta', 'readwrite', (s) => s.put(v, k));
  const kuyrukHepsi = () => tx('kuyruk', 'readonly', (s) => s.getAll()).then((l) => (l || []).sort((a, b) => a.ts - b.ts));
  const kuyrukYaz = (o) => tx('kuyruk', 'readwrite', (s) => s.put(o));
  const kuyrukSil = (k) => tx('kuyruk', 'readwrite', (s) => s.delete(k));

  // ------------------------------------------------------------- durum
  let kat = null;                  // katalog
  let urunById = new Map();
  let secili = null;               // paneldeki ürün
  let ag = 'bilinmiyor';           // 'acik' | 'kapali'
  let oturumKapali = false;

  const uyari = (m, tur) => { $('#uyari').innerHTML = m ? '<div class="mesaj ' + (tur || 'hata') + '">' + m + '</div>' : ''; };
  const agYaz = () => {
    const e = $('#ag');
    e.textContent = ag === 'acik' ? 'Sunucuya bağlı' : ag === 'kapali' ? 'Çevrimdışı' : 'Kontrol ediliyor';
    e.className = 'rozet ' + (ag === 'acik' ? 'ok' : ag === 'kapali' ? 'az' : '');
  };

  function katalogKur(k) {
    kat = k;
    urunById = new Map(k.urunler.map((u) => [u.id, Object.assign(u, { a: aramaNorm(u.ad + ' ' + u.sku + ' ' + u.marka) })]));
    $('#kat').textContent = k.urunler.length + ' ürün · ' + new Date(k.uretildi).toLocaleString('tr-TR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
    const sel = $('#pKonum'); sel.innerHTML = k.konumlar.map((l) => '<option value="' + l.id + '">' + kacis(l.kod) + '</option>').join('');
    const son = localStorage.getItem('konum'); if (son && k.konumlar.some((l) => String(l.id) === son)) sel.value = son;
    $('#pKonumKutu').hidden = k.konumlar.length <= 1;
  }

  async function katalogGetir() {
    try {
      const r = await fetch('/api/katalog', { cache: 'no-store', credentials: 'same-origin' });
      if (r.status === 401) { oturumKapali = true; ag = 'acik'; agYaz(); return false; }
      if (!r.ok) throw new Error('http ' + r.status);
      const k = await r.json();
      await metaYaz('katalog', k);
      katalogKur(k); ag = 'acik'; agYaz(); return true;
    } catch (e) { ag = 'kapali'; agYaz(); return false; }
  }

  // ------------------------------------------------------------- kod çözme (sunucudaki kod_coz ile aynı mantık)
  function kodCoz(metin) {
    let m = String(metin || '').trim();
    if (m.includes('/')) m = m.replace(/\/+$/, '').split('/').pop();
    const n = norm(m);
    if (!n || !kat) return [];
    return kat.kodlar[n] || [];
  }

  function ara(q) {
    const kel = aramaNorm(q).split(/\s+/).filter(Boolean);
    if (!kel.length || !kat) return [];
    return [...urunById.values()].filter((u) => kel.every((k) => u.a.includes(k))).slice(0, 12);
  }

  function bekleyenFark(pid, kuyruk) {
    return kuyruk.filter((i) => i.urun === pid).reduce((t, i) => t + (i.yon === 'giris' ? i.miktar_milli : -i.miktar_milli), 0);
  }

  // ------------------------------------------------------------- panel
  async function sec(pid, tekrarArttir) {
    const u = urunById.get(pid); if (!u) return;
    if (secili === pid && tekrarArttir) {                      // aynı ürün yeniden okutuldu: miktar +1
      const m = miktarOku($('#pMiktar').value) || 0; $('#pMiktar').value = miktarYaz(m + 1000); return;
    }
    secili = pid;
    $('#sonuclar').innerHTML = '';
    $('#pAd').textContent = u.ad; $('#pAlt').textContent = u.sku + (u.marka ? ' · ' + u.marka : '');
    const st = kat.stok[String(pid)] || {}; const top = Object.values(st).reduce((a, b) => a + b, 0);
    const fark = bekleyenFark(pid, await kuyrukHepsi());
    $('#pStok').textContent = 'Katalogda: ' + miktarYaz(top) + (fark ? ' (telefonda bekleyen: ' + (fark > 0 ? '+' : '') + miktarYaz(fark) + ')' : '');
    $('#pMiktar').value = '1'; $('#pNot').value = '';
    const yon = localStorage.getItem('yon') || 'cikis'; document.querySelector('input[name=yon][value=' + yon + ']').checked = true;
    turYaz();
    $('#panel').hidden = false; $('#pMiktar').focus(); $('#pMiktar').select();
    $('#panel').scrollIntoView({ block: 'nearest' });
  }
  const yonSecili = () => document.querySelector('input[name=yon]:checked').value;
  function turYaz() {
    const liste = window.DEPO[yonSecili()];
    const kayitli = localStorage.getItem('tur-' + yonSecili());
    $('#pTur').innerHTML = liste.map(([k, ad], i) => '<label><input type="radio" name="tur" value="' + k + '"' + ((kayitli ? kayitli === k : i === 0) ? ' checked' : '') + '><span>' + kacis(ad) + '</span></label>').join('');
  }
  document.querySelectorAll('input[name=yon]').forEach((r) => r.addEventListener('change', turYaz));

  async function kaydet() {
    if (secili == null) return;
    const m = miktarOku($('#pMiktar').value);
    if (!m) { uyari('Miktar anlaşılamadı. Örnek: 2 veya 2,5'); return; }
    uyari('');
    const yon = yonSecili(); const tur = document.querySelector('input[name=tur]:checked').value;
    const konum = parseInt($('#pKonum').value, 10);
    localStorage.setItem('yon', yon); localStorage.setItem('tur-' + yon, tur); localStorage.setItem('konum', String(konum));
    const u = urunById.get(secili);
    await kuyrukYaz({ anahtar: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2)), urun: secili, ad: u.ad, konum, konumKod: ($('#pKonum').selectedOptions[0] || {}).textContent || '',
      yon, tur, miktar_milli: m, not: $('#pNot').value.trim(), ts: Date.now(), durum: 'bekliyor', mesaj: '' });
    secili = null; $('#panel').hidden = true;
    navigator.vibrate && navigator.vibrate(40);
    await kuyrukCiz(); senkron();
    $('#ara').focus();
  }
  $('#pKaydet').addEventListener('click', kaydet);
  $('#pMiktar').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); kaydet(); } });
  $('#pIptal').addEventListener('click', () => { secili = null; $('#panel').hidden = true; $('#ara').focus(); });

  // ------------------------------------------------------------- kuyruk ve senkron
  async function kuyrukCiz() {
    const l = await kuyrukHepsi();
    $('#kuyruk').innerHTML = l.length ? l.map((i) => '<div class="kart sat ' + (i.durum === 'hata' ? 'hatali' : 'bekle') + '"><div><div class="ad">' + kacis(i.ad) + '</div><div class="alt">' +
      (i.yon === 'giris' ? '+' : '−') + miktarYaz(i.miktar_milli) + ' · ' + kacis(i.konumKod || '') + (i.durum === 'hata' ? ' · <b>' + kacis(i.mesaj) + '</b>' : ' · bekliyor') + '</div></div>' +
      (i.durum === 'hata' ? '<button class="sil" data-sil="' + i.anahtar + '">Sil</button>' : '') + '</div>').join('') : '<div class="kart alt">Bekleyen işlem yok.</div>';
    const bekleyen = l.filter((i) => i.durum !== 'hata').length;
    const g = $('#gonder'); g.hidden = bekleyen === 0; g.textContent = 'Gönder (' + bekleyen + ')';
  }
  $('#kuyruk').addEventListener('click', async (e) => { const k = e.target.dataset && e.target.dataset.sil; if (k) { await kuyrukSil(k); kuyrukCiz(); } });

  let gonderiliyor = false;
  async function senkron() {
    if (gonderiliyor) return; gonderiliyor = true;
    try {
      const bekleyen = (await kuyrukHepsi()).filter((i) => i.durum !== 'hata');
      if (!bekleyen.length) { await katalogGetir(); return; }
      let o;
      try { o = await fetch('/api/oturum', { cache: 'no-store', credentials: 'same-origin' }); } catch (e) { ag = 'kapali'; agYaz(); return; }
      if (o.status === 401) { oturumKapali = true; uyari('Oturum kapanmış. <a href="/giris?sonra=/depo">Giriş yapın</a>; bekleyen işlemler telefonda saklı, kaybolmaz.'); return; }
      const { csrf } = await o.json();
      let r;
      try {
        r = await fetch('/api/senkron', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-CSRF': csrf },
          body: JSON.stringify({ islemler: bekleyen.slice(0, 200).map(({ anahtar, urun, konum, yon, tur, miktar_milli, not }) => ({ anahtar, urun, konum, yon, tur, miktar_milli, not })) }) });
      } catch (e) { ag = 'kapali'; agYaz(); return; }
      ag = 'acik'; agYaz();
      if (!r.ok) { uyari('Gönderilemedi (sunucu ' + r.status + '). Bekleyen işlemler saklı.'); return; }
      uyari('');
      const { sonuc } = await r.json(); const byKey = new Map(bekleyen.map((i) => [i.anahtar, i]));
      for (const s of sonuc) {
        const it = byKey.get(s.anahtar); if (!it) continue;
        if (s.ok) await kuyrukSil(s.anahtar);
        else { it.durum = 'hata'; it.mesaj = s.mesaj; await kuyrukYaz(it); }
      }
      await katalogGetir();
    } finally { gonderiliyor = false; await kuyrukCiz(); }
  }
  $('#gonder').addEventListener('click', senkron);
  window.addEventListener('online', senkron);
  window.addEventListener('offline', () => { ag = 'kapali'; agYaz(); });
  setInterval(() => { if (!document.hidden) senkron(); }, 30000);

  // ------------------------------------------------------------- arama / okuyucu / kamera ortak giriş
  function kodGeldi(metin, kamera) {
    const ids = kodCoz(metin);
    if (ids.length === 1) { sec(ids[0], kamera); return true; }
    if (ids.length > 1) { sonucYaz(ids.map((i) => urunById.get(i)).filter(Boolean)); return true; }
    return false;
  }
  function sonucYaz(liste) {
    $('#sonuclar').innerHTML = liste.length ? liste.map((u) => '<div class="kart sat" data-id="' + u.id + '"><div><div class="ad">' + kacis(u.ad) + '</div><div class="alt">' + kacis(u.sku) + (u.marka ? ' · ' + kacis(u.marka) : '') + '</div></div></div>').join('') : '<div class="kart alt">Bulunamadı. Katalog son güncellemeden sonra eklenen ürün olabilir.</div>';
  }
  $('#sonuclar').addEventListener('click', (e) => { const k = e.target.closest('[data-id]'); if (k) sec(parseInt(k.dataset.id, 10)); });
  $('#araForm').addEventListener('submit', (e) => {
    e.preventDefault(); const q = $('#ara').value.trim(); if (!q) return;
    if (!kodGeldi(q, false)) sonucYaz(ara(q));
    $('#ara').value = '';
  });
  $('#ara').addEventListener('input', () => { const q = $('#ara').value; if (q.trim().length >= 2 && !/^\s*[A-Za-z]?\d{6,}\s*$/.test(q)) sonucYaz(ara(q)); else if (!q.trim()) $('#sonuclar').innerHTML = ''; });

  // ------------------------------------------------------------- kamera
  let akim = null, algila = null, zxing = false, sonKod = '', gorulmedi = 0;
  async function kameraAc() {
    $('#kameraMesaj').textContent = 'Kamera açılıyor…';
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      $('#kameraMesaj').innerHTML = 'Bu adreste kamera kullanılamıyor: tarayıcılar kamerayı yalnızca <b>https</b> adreslerinde açar. Okutucu veya elle arama çalışmaya devam eder.'; return;
    }
    try {
      akim = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 } }, audio: false });
    } catch (e) { $('#kameraMesaj').textContent = 'Kamera izni verilmedi veya kamera yok (' + (e.name || e) + ').'; return; }
    const v = $('#video'); v.srcObject = akim; v.hidden = false; await v.play().catch(() => {});
    $('#kameraAc').hidden = true; $('#kameraMesaj').textContent = 'Okutun: etiketteki QR veya barkod.';
    const bicim = ['qr_code', 'code_128', 'ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_39'];
    try { if ('BarcodeDetector' in window) { const d = (await BarcodeDetector.getSupportedFormats()); if (['qr_code', 'code_128', 'ean_13'].every((f) => d.includes(f))) algila = new BarcodeDetector({ formats: bicim.filter((f) => d.includes(f)) }); } } catch (e) { algila = null; }
    if (!algila) { zxing = true; window.ZXingWASM.setZXingModuleOverrides({ locateFile: (p, pre) => (p.endsWith('.wasm') ? '/static/vendor/zxing_reader.wasm' : pre + p) }); }
    dongu();
  }
  $('#kameraAc').addEventListener('click', kameraAc);
  const tuval = document.createElement('canvas'); const tx2 = tuval.getContext('2d', { willReadFrequently: true });
  async function dongu() {
    const v = $('#video');
    if (!akim) return;
    try {
      if (v.readyState >= 2 && !document.hidden) {
        let metin = '';
        if (algila) { const r = await algila.detect(v); if (r.length) metin = r[0].rawValue; }
        else {
          const olcek = Math.min(1, 960 / v.videoWidth); tuval.width = Math.round(v.videoWidth * olcek); tuval.height = Math.round(v.videoHeight * olcek);
          tx2.drawImage(v, 0, 0, tuval.width, tuval.height);
          const r = await window.ZXingWASM.readBarcodes(tx2.getImageData(0, 0, tuval.width, tuval.height), { formats: ['QRCode', 'Code128', 'EAN13', 'EAN8', 'UPCA', 'UPCE', 'Code39'], maxNumberOfSymbols: 1 });
          if (r.length && r[0].isValid !== false) metin = r[0].text;
        }
        if (metin) {
          gorulmedi = 0;
          if (metin !== sonKod) { sonKod = metin; if (!kodGeldi(metin, true)) { $('#kameraMesaj').textContent = 'Tanınmayan kod: ' + metin; navigator.vibrate && navigator.vibrate([30, 60, 30]); } else $('#kameraMesaj').textContent = 'Okundu: ' + metin; }
        } else if (++gorulmedi > 4) sonKod = '';              // kod görüş alanından çıktı: aynısı tekrar okutulabilir
      }
    } catch (e) { /* tek kare hatası taramayı durdurmasın */ }
    setTimeout(dongu, zxing ? 160 : 100);
  }

  // ------------------------------------------------------------- başlangıç
  (async () => {
    agYaz();
    try { const k = await metaOku('katalog'); if (k) katalogKur(k); } catch (e) { /* IndexedDB yok: katalog çevrimiçi gelir */ }
    await kuyrukCiz();
    const tamam = await katalogGetir();
    if (!kat) uyari(tamam ? '' : 'Katalog henüz telefona yüklenmedi. Bir kere ağa bağlıyken bu sayfayı açın.');
    senkron();
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {});
    $('#ara').focus();
  })();
})();
