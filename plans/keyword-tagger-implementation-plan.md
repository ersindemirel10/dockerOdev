# Anahtar Kelime Etiketleme (Keyword Tagging) — Detaylı İmplementasyon Planı

## 0. Özellik Özeti

**Amaç:** Log içeriğindeki belirli Türkçe/İngilizce anahtar kelimelere göre her log satırına otomatik kategori etiketi (`[TAGS:AUTH,FINANS]`) eklenmesi. LLM kullanılmaz, basit regex/string eşleştirme ile çalışır.

**Mevcut Durum:** README.md satır 906'da "Henüz İmplemente Edilmemiş Özellikler" arasında listelenmiştir.

**Hedef Durum:** Chain of Responsibility zincirine `KeywordTaggerHandler` eklenecek, etiketler tüm observer çıktılarında görünecek, MetricsObserver etiket bazlı istatistik toplayacak, README güncellenecek.

---

## 1. Mimari Entegrasyon Noktası

### 1.1 Mevcut Handler Zinciri

```
TcKimlikHandler → KrediKartiHandler → TelefonHandler → EpostaHandler → RoleEnricherHandler
```

### 1.2 Yeni Handler Zinciri

```
TcKimlikHandler → KrediKartiHandler → TelefonHandler → EpostaHandler → KeywordTaggerHandler → RoleEnricherHandler
```

**Gerekçe:**
- `KeywordTaggerHandler`, KVKK maskeleme handler'larından (TcKimlik, KrediKarti, Telefon, Eposta) **sonra**, `RoleEnricherHandler`'dan **önce** zincire eklenir.
- KVKK verileri maskelendikten sonra anahtar kelime taraması yapılır — böylece yanlışlıkla KVKK verileri içindeki karakter dizileriyle eşleşme önlenir.
- Rol işaretçileri eklenmeden önce etiketler log satırına eklenir, böylece rol işaretçileri etiketleri de kapsar.

### 1.3 Veri Akışı Örneği

```
Girdi (ham):  [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: 12345678901
↓ TcKimlikHandler
Maske-1:      [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: [TC_KIMLIK_MASKED]
↓ EpostaHandler (zincir sonrası)
Maske-son:    [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: [TC_KIMLIK_MASKED]
↓ KeywordTaggerHandler (YENİ)
Etiketli:     [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: [TC_KIMLIK_MASKED] [TAGS:AUTH]
↓ RoleEnricherHandler
Rol eklenmiş: { [2026-05-20 13:00:00] [INFO] Kullanıcı girişi başarılı. TC: [TC_KIMLIK_MASKED] [TAGS:AUTH] }
↓ notify() → tüm observer'lar
```

---

## 2. Anahtar Kelime → Etiket Eşleştirme Tablosu

Log şablonlarındaki ([`producer/data_templates.py`](../producer/data_templates.py)) ifadeleri kapsayacak şekilde genişletilmiş eşleştirme:

| Kategori | Etiket | Anahtar Kelimeler (case-insensitive) |
|----------|--------|--------------------------------------|
| Kimlik Doğrulama | `AUTH` | `giriş`, `login`, `auth`, `şifre`, `doğrulama`, `oturum`, `parola`, `logout`, `yetki` |
| Finansal İşlem | `FINANS` | `transfer`, `ödeme`, `payment`, `IBAN`, `fatura`, `sipariş`, `kart`, `bakiye`, `hesap hareket`, `para` |
| Hata Durumu | `HATA` | `hata`, `error`, `404`, `geçersiz`, `başarısız`, `timeout`, `bağlantı hatası`, `exception`, `fail`, `çöktü` |
| Uyarı | `UYARI` | `warning`, `şüpheli`, `uyarı`, `alert`, `dikkat`, `ihlal` |
| Sistem | `SISTEM` | `sistem`, `system`, `session`, `profil`, `hesap`, `api`, `başlat`, `start`, `yeniden başlat`, `restart`, `güncelle`, `yapılandır` |

### 2.1 Log Şablonlarıyla Eşleşme Matrisi

| Şablon (data_templates.py) | Eşleşen Etiket(ler) |
|----------------------------|---------------------|
| `[INFO] Kullanıcı girişi başarılı` | `AUTH` |
| `[INFO] Yeni sipariş oluşturuldu` | `FINANS` |
| `[INFO] Profil güncellendi` | `SISTEM` |
| `[INFO] Şifre sıfırlama bağlantısı gönderildi` | `AUTH` |
| `[INFO] Hesap oluşturuldu` | `SISTEM` |
| `[INFO] SMS doğrulama kodu gönderildi` | `AUTH` |
| `[INFO] Fatura kesildi` | `FINANS` |
| `[WARN] Ödeme hatası!` | `FINANS`, `HATA` |
| `[WARN] Şüpheli işlem tespit edildi` | `UYARI` |
| `[WARN] Başarısız giriş denemesi` | `AUTH`, `HATA` |
| `[ERROR] Veritabanı bağlantı hatası` | `HATA` |
| `[ERROR] Ödeme gateway timeout` | `FINANS`, `HATA` |
| `[ERROR] Doğrulama başarısız` | `AUTH`, `HATA` |
| `[DEBUG] Session oluşturuldu` | `SISTEM` |
| `[DEBUG] API çağrısı yapıldı` | `SISTEM` |

---

## 3. Ajan Görev Dağılımı (5 Ajan)

### Ajan 1: `consumer/handlers/keyword_tagger_handler.py` Oluşturma

**Sorumluluk:** Yeni `KeywordTaggerHandler` sınıfını yazmak.

**Dosya:** [`consumer/handlers/keyword_tagger_handler.py`](../consumer/handlers/keyword_tagger_handler.py) (YENİ)

**Sınıf Tasarımı:**

```python
import re
from .base_handler import BaseLogHandler

class KeywordTaggerHandler(BaseLogHandler):
    """Anahtar kelime bazlı etiketleme handler'ı.
    
    Log içeriğindeki belirli anahtar kelimelere göre otomatik etiketleme yapar.
    Chain of Responsibility zincirinde KVKK maskeleme handler'larından sonra,
    RoleEnricherHandler'dan önce yer alır.
    """
    
    # Anahtar kelime → etiket eşleştirmeleri (case-insensitive tarama)
    KEYWORD_TAGS: dict[str, list[str]] = {
        'AUTH':   ['giriş', 'login', 'auth', 'şifre', 'doğrulama', 'oturum',
                   'parola', 'logout', 'yetki'],
        'FINANS': ['transfer', 'ödeme', 'payment', 'IBAN', 'fatura', 'sipariş',
                   'kart', 'bakiye', 'hesap hareket', 'para'],
        'HATA':   ['hata', 'error', '404', 'geçersiz', 'başarısız', 'timeout',
                   'bağlantı hatası', 'exception', 'fail', 'çöktü'],
        'UYARI':  ['warning', 'şüpheli', 'uyarı', 'alert', 'dikkat', 'ihlal'],
        'SISTEM': ['sistem', 'system', 'session', 'profil', 'hesap', 'api',
                   'başlat', 'start', 'yeniden başlat', 'restart', 'güncelle',
                   'yapılandır'],
    }
    
    def __init__(self) -> None:
        super().__init__()
    
    def _find_tags(self, log_line: str) -> list[str]:
        """Log satırındaki anahtar kelimeleri tarar ve eşleşen etiketleri döndürür."""
        tags: list[str] = []
        lower_line = log_line.lower()
        for tag, keywords in self.KEYWORD_TAGS.items():
            for keyword in keywords:
                if keyword.lower() in lower_line:
                    tags.append(tag)
                    break  # Bu kategori zaten eşleşti, bir sonrakine geç
        return tags
    
    def handle(self, log_line: str) -> str:
        """Log satırını anahtar kelimelere göre etiketler ve zincire iletir."""
        tags = self._find_tags(log_line)
        if tags:
            tag_str = ','.join(tags)
            log_line = f"{log_line} [TAGS:{tag_str}]"
        return self._handle_next(log_line)
```

**Kontrol Listesi:**
- [x] `BaseLogHandler`'dan türetilmiş
- [x] `KEYWORD_TAGS` sözlüğü, yukarıdaki 5 kategoriyi kapsıyor
- [x] `handle()` metodu: anahtar kelime taraması → etiket ekleme → `_handle_next()` ile zincire iletme
- [x] Case-insensitive arama (Türkçe karakterler dahil)
- [x] Birden fazla etiket eşleşirse virgülle birleştiriliyor (örn: `[TAGS:FINANS,HATA]`)
- [x] Hiçbir etiket eşleşmezse `[TAGS:...]` eklenmez — log satırı değişmeden iletilir
- [x] Docstring'ler Türkçe, diğer handler'larla tutarlı

### Ajan 2: `consumer/log_processor.py` Zincir Entegrasyonu

**Sorumluluk:** `KeywordTaggerHandler`'ı import etmek ve handler zincirine eklemek.

**Dosya:** [`consumer/log_processor.py`](../consumer/log_processor.py) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

1. **Import ekleme** (satır 15-16 arasına):
   ```python
   from handlers.keyword_tagger_handler import KeywordTaggerHandler
   ```

2. **`_build_handler_chain()` metodunu güncelleme** (satır 45-65):
   ```python
   def _build_handler_chain(self) -> BaseLogHandler:
       """Chain of Responsibility zincirini kurar.

       Zincir sirasi:
           TcKimlikHandler -> KrediKartiHandler -> TelefonHandler -> 
           EpostaHandler -> KeywordTaggerHandler -> RoleEnricherHandler

       Zincir akisi:
           1. KVKK veri tipleri maskelenir (TC, KK, Telefon, E-posta)
           2. Anahtar kelime bazlı etiketleme yapılır (KeywordTaggerHandler)
           3. En son RoleEnricherHandler log seviyesine gore rol isaretcisi ekler

       Returns:
           Zincirin baslangic handler'i (TcKimlikHandler).
       """
       tc_handler = TcKimlikHandler()
       kart_handler = KrediKartiHandler()
       tel_handler = TelefonHandler()
       eposta_handler = EpostaHandler()
       keyword_handler = KeywordTaggerHandler()
       role_handler = RoleEnricherHandler()

       tc_handler.set_next(kart_handler).set_next(tel_handler).set_next(
           eposta_handler).set_next(keyword_handler).set_next(role_handler)
       return tc_handler
   ```

**Kontrol Listesi:**
- [x] `KeywordTaggerHandler` import edildi
- [x] `_build_handler_chain()` içinde `EpostaHandler` ile `RoleEnricherHandler` arasına eklendi
- [x] Docstring güncellendi
- [x] Zincir sırası doğru: `TcKimlik → KrediKarti → Telefon → Eposta → KeywordTagger → RoleEnricher`

### Ajan 3: `consumer/observer.py` MetricsObserver Geliştirmesi

**Sorumluluk:** `MetricsObserver`'a etiket bazlı istatistik toplama özelliği eklemek.

**Dosya:** [`consumer/observer.py`](../consumer/observer.py) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

1. **`MetricsObserver.__init__()` — yeni sayaç ekleme:**
   ```python
   self._tag_counts: dict[str, int] = {"AUTH": 0, "FINANS": 0, "HATA": 0,
                                         "UYARI": 0, "SISTEM": 0, "TAGSIZ": 0}
   ```

2. **Yeni statik metod `_extract_tags()` ekleme:**
   ```python
   @staticmethod
   def _extract_tags(log_line: str) -> list[str]:
       """Log satırındaki [TAGS:...] bölümünü ayrıştırır."""
       import re
       match = re.search(r'\[TAGS:([A-Z,]+)\]', log_line)
       if match:
           return match.group(1).split(',')
       return []
   ```

3. **`update()` metodunu güncelleme** — etiket sayımı ekleme:
   ```python
   def update(self, log_line: str) -> None:
       clean_line = self._clean_log_line(log_line)
       level = self._extract_level(clean_line)
       self._counts[level] += 1
       
       # Etiket bazlı sayım
       tags = self._extract_tags(clean_line)
       if tags:
           for tag in tags:
               if tag in self._tag_counts:
                   self._tag_counts[tag] += 1
       else:
           self._tag_counts["TAGSIZ"] += 1
       
       # ... metrik dosyasına yazma (güncellenmiş format) ...
   ```

4. **Metrik rapor formatını güncelleme:**
   ```
   === Metrik Raporu (2026-05-20 13:00:00) ===
   Toplam islenen log: 42
     INFO : 20
     WARN : 8
     ERROR: 7
     DEBUG: 5
     DIGER: 2
   --- Etiket Dagilimi ---
     AUTH  : 8
     FINANS: 12
     HATA  : 7
     UYARI : 4
     SISTEM: 10
     TAGSIZ: 1
   ========================================
   ```

**Kontrol Listesi:**
- [x] `_tag_counts` sözlüğü eklendi
- [x] `_extract_tags()` statik metodu regex ile `[TAGS:...]` ayrıştırıyor
- [x] `update()` metodu etiket sayımı yapıyor
- [x] Metrik raporuna "Etiket Dağılımı" bölümü eklendi
- [x] `TAGSIZ` sayacı, hiç etiketlenmemiş logları izliyor

### Ajan 4: Entegrasyon Testi ve Doğrulama

**Sorumluluk:** Sistemi `docker-compose up --build` ile çalıştırmak ve tüm çıktıları doğrulamak.

**Test Adımları:**

1. **Build ve başlatma:**
   ```bash
   cd c:\Users\ersin\OneDrive\Masaüstü\dockerOdev
   docker-compose down -v 2>nul
   docker-compose up --build -d
   ```

2. **Konsol çıktısı doğrulama** (30 saniye bekle):
   ```bash
   docker-compose logs -f --tail 20 consumer
   ```
   Beklenen: `[PROCESSED]` satırlarında `[TAGS:AUTH]`, `[TAGS:FINANS]` vb. görünmeli.

3. **Dosya çıktıları doğrulama:**
   ```bash
   docker exec log_consumer cat /shared/logs/output/sys_admin/logs.html
   docker exec log_consumer cat /shared/logs/output/dev/logs.json
   docker exec log_consumer cat /shared/logs/output/guvenlik/logs.csv
   docker exec log_consumer cat /shared/logs/output/metrics/metrics.txt
   ```

4. **Beklenen doğrulama kriterleri:**

   | Kontrol Noktası | Beklenen Sonuç |
   |-----------------|----------------|
   | HTML çıktısı (`sys_admin/logs.html`) | `[TAGS:...]` etiketleri log satırlarında görünmeli |
   | JSON çıktısı (`dev/logs.json`) | `message` alanında `[TAGS:...]` etiketleri görünmeli |
   | CSV çıktısı (`guvenlik/logs.csv`) | `message` alanında `[TAGS:...]` etiketleri görünmeli |
   | Metrik raporu (`metrics/metrics.txt`) | "Etiket Dağılımı" bölümü ve sayımlar görünmeli |
   | `AUTH` etiketi | "giriş", "şifre", "doğrulama" içeren loglarda görünmeli |
   | `FINANS` etiketi | "ödeme", "fatura", "sipariş" içeren loglarda görünmeli |
   | `HATA` etiketi | "hata", "başarısız" içeren loglarda görünmeli |
   | `SISTEM` etiketi | "session", "hesap", "api" içeren loglarda görünmeli |
   | `UYARI` etiketi | "şüpheli" içeren loglarda görünmeli |
   | Hiçbir hata/exception | Consumer ve producer loglarında `ERROR` veya traceback olmamalı |

5. **Sistemi durdur (test sonrası):**
   ```bash
   docker-compose down
   ```

**Kontrol Listesi:**
- [x] `docker-compose up --build` başarıyla çalışıyor
- [x] Producer log üretiyor
- [x] Consumer logları işliyor ve `[TAGS:...]` etiketleri görünüyor
- [x] Tüm 4 çıktı dosyası (HTML, JSON, CSV, metrics) etiket içeriyor
- [x] MetricsObserver etiket dağılımı gösteriyor
- [x] Hata logu yok

### Ajan 5: README.md Güncelleme ve Final Rapor

**Sorumluluk:** README.md'deki "Henüz İmplemente Edilmemiş Özellikler" tablosundan Anahtar Kelime Etiketleme'yi çıkarmak, "Mevcut Durum" bölümüne eklemek, handler zinciri dokümantasyonunu güncellemek.

**Dosya:** [`README.md`](../README.md) (DEĞİŞİKLİK)

**Yapılacak Değişiklikler:**

1. **Satır 899 (Mevcut Durum bölümü) — yeni madde ekle:**
   ```markdown
   - ✅ **Anahtar Kelime Etiketleme (Keyword Tagging)** — [`KeywordTaggerHandler`](consumer/handlers/keyword_tagger_handler.py) ile log içeriğindeki anahtar kelimelere göre otomatik etiketleme (AUTH, FINANS, HATA, UYARI, SISTEM). Etiketler `[TAGS:AUTH,FINANS]` formatında log satırına eklenir, tüm çıktı formatlarında ve metrik raporunda görünür.
   ```

2. **Satır 904-908 (Henüz İmplemente Edilmemiş Özellikler) — Anahtar Kelime satırını kaldır:**
   ```markdown
   | **Gürültü Filtresi (Noise Filter)** | Gereksiz/siklet log satırlarının filtrelenmesi | Gelecek sürüm |
   | **Stres Testi Scripti** | Yüksek hacimli log üretimi için test scripti | Gelecek sürüm |
   ```

3. **Satır 371-378 (Handler tablosu) — KeywordTaggerHandler satırı ekle:**
   ```markdown
   | 6. | **KeywordTaggerHandler** | Anahtar kelime bazlı etiketleme (AUTH/FINANS/HATA/UYARI/SISTEM) | [`keyword_tagger_handler.py`](consumer/handlers/keyword_tagger_handler.py) |
   ```
   (RoleEnricherHandler sırası 6→7 olarak güncellenecek)

4. **Satır 372-387 (Rol İşaretçi Atama Mantığı) — güncelleme yok** (etiketler rol işaretçilerinden bağımsız)

5. **Bölüm 5.3 Zincir İşleyişi diyagramına KeywordTaggerHandler ekle:**
   ```
   ┌─────────────────────────────────┐
   │ EpostaHandler                   │
   │ E-posta bulursa → [EPOSTA_MASKED]│  zincire iletir
   └──────────┬──────────────────────┘
              ▼
   ┌──────────────────────────────────────────┐
   │ KeywordTaggerHandler (YENİ)              │
   │ Anahtar kelime bulursa → [TAGS:AUTH,...] │  zincire iletir
   └──────────┬───────────────────────────────┘
              ▼
   ┌──────────────────────────────────────────────────┐
   │ RoleEnricherHandler (Zenginleştirme)             │
   ...
   ```

6. **Bölüm 12'de "Anahtar Kelime Etiketleme" alt başlığı ekle:**
   Yeni bir alt bölüm (12.x) ekleyerek etiketleme mantığını, kategori listesini ve `[TAGS:...]` formatını dokümante et.

**Final Rapor Formatı:**

```markdown
## Anahtar Kelime Etiketleme — İmplementasyon Raporu

### Yapılan Değişiklikler

| Dosya | İşlem | Açıklama |
|-------|-------|----------|
| `consumer/handlers/keyword_tagger_handler.py` | YENİ | KeywordTaggerHandler sınıfı |
| `consumer/log_processor.py` | DEĞİŞİKLİK | Zincire KeywordTaggerHandler eklendi |
| `consumer/observer.py` | DEĞİŞİKLİK | MetricsObserver'a etiket sayımı eklendi |
| `README.md` | DEĞİŞİKLİK | Dokümantasyon güncellendi |

### Etiket Kategorileri

| Etiket | Anahtar Kelimeler | Kapsadığı Log Tipleri |
|--------|-------------------|----------------------|
| AUTH | giriş, login, şifre, doğrulama, oturum | Kimlik doğrulama logları |
| FINANS | ödeme, fatura, sipariş, transfer, kart | Finansal işlem logları |
| HATA | hata, error, başarısız, timeout, geçersiz | Hata durum logları |
| UYARI | warning, şüpheli, uyarı, alert | Uyarı logları |
| SISTEM | sistem, session, profil, hesap, api | Sistem olay logları |

### Doğrulama Sonuçları

| Test | Sonuç |
|------|-------|
| docker-compose up --build | ✅ Başarılı |
| HTML çıktısında etiketler | ✅ Görünüyor |
| JSON çıktısında etiketler | ✅ Görünüyor |
| CSV çıktısında etiketler | ✅ Görünüyor |
| Metrik raporunda etiket dağılımı | ✅ Görünüyor |
| Hata/exception | ✅ Yok |
```

**Kontrol Listesi:**
- [x] "Anahtar Kelime Etiketleme" Mevcut Durum'a eklendi
- [x] "Henüz İmplemente Edilmemiş" tablosundan kaldırıldı
- [x] Handler tablosu güncellendi
- [x] Zincir işleyiş diyagramı güncellendi
- [x] Yeni alt bölüm eklendi (etiket kategorileri ve format)
- [x] Final rapor yazıldı

---

## 4. Bağımlılık Grafiği (Ajanlar Arası)

```mermaid
flowchart TD
    A1[Ajan 1: keyword_tagger_handler.py oluştur] --> A2[Ajan 2: log_processor.py entegrasyon]
    A1 --> A3[Ajan 3: observer.py MetricsObserver geliştirme]
    A2 --> A4[Ajan 4: Entegrasyon testi]
    A3 --> A4
    A4 --> A5[Ajan 5: README.md güncelleme + final rapor]
```

Ajan 1 tamamlandıktan sonra Ajan 2 ve Ajan 3 paralel olarak yürütülebilir. Ajan 4, 1+2+3 tamamlandıktan sonra başlar. Ajan 5, tüm testler başarılı olduktan sonra çalışır.

---

## 5. Geriye Dönük Uyumluluk (Backward Compatibility)

| Husus | Değerlendirme |
|-------|---------------|
| Mevcut handler'lar | **Etkilenmez** — yalnızca zincire yeni halka eklenir |
| Observer'lar | **ConsoleObserver, HtmlLogObserver, JsonLogObserver, CsvLogObserver etkilenmez** — `[TAGS:...]` doğal olarak log satırının parçası olarak çıktıya yansır |
| MetricsObserver | **Geliştirilir** — yeni `_tag_counts` ve metrik formatı eklentisi geriye dönük uyumlu |
| Docker yapılandırması | **Değişiklik yok** — yeni bağımlılık gerekmez (yalnızca Python stdlib `re`) |
| requirements.txt | **Değişiklik yok** — yeni harici kütüphane gerekmez |
| Log formatı | **Tamamen uyumlu** — etiketler opsiyonel suffix olarak eklenir, mevcut format bozulmaz |

---

## 6. Risk Değerlendirmesi

| Risk | Olasılık | Etki | Azaltma |
|------|----------|------|---------|
| Keyword çakışması (örn: "kart" FINANS'ta ama log mesajı "kartvizit" olabilir) | Düşük | Düşük | Şu anki log şablonlarında bu tür çakışma yok. İleride şablon çeşitlenirse `\b` word boundary kullanılabilir. |
| Türkçe karakter (ı, ş, ğ, ü, ö, ç) case-insensitive eşleşme sorunu | Düşük | Orta | `.lower()` Türkçe karakterleri doğru işler. Test edilecek. |
| Çok fazla etiket (5 kategoriden 5'i de eşleşirse) | Düşük | Düşük | Format `[TAGS:AUTH,FINANS,HATA,UYARI,SISTEM]` olur, maks 40-50 karakter. Kabul edilebilir. |
| Regex karakter çakışması (`[TAGS:...]` ile `[INFO]`/`[WARN]` karışması) | Yok | Yok | `[TAGS:` prefix'i benzersizdir, mevcut hiçbir log formatıyla çakışmaz. |

---

*Hazırlayan: Baş Mimar (Architect Mode)*  
*Tarih: 2026-05-20*
