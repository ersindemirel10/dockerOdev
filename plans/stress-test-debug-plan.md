# Stres Testi Debug Planı — Baş Mimar İncelemesi

**Hazırlayan:** Baş Mimar (Architect Mode)  
**Tarih:** 2026-05-20  
**Kapsam:** [`tests/stress_test.py`](../tests/stress_test.py) ile etkileşimde bulunan tüm modüllerin hata ayıklama planı

---

## 0. İnceleme Metodolojisi

Aşağıdaki 11 dosya satır-satır çapraz referanslanarak analiz edilmiştir:

| # | Dosya | Rol |
|---|-------|-----|
| 1 | [`tests/stress_test.py`](../tests/stress_test.py) | Test orkestratörü (963 satır) |
| 2 | [`consumer/observer.py`](../consumer/observer.py) | Observer'lar + MetricsObserver çıktı formatı (420 satır) |
| 3 | [`consumer/log_processor.py`](../consumer/log_processor.py) | Consumer ana döngü + kuyruk okuma (250 satır) |
| 4 | [`consumer/handlers/base_handler.py`](../consumer/handlers/base_handler.py) | Chain of Responsibility soyut sınıfı (52 satır) |
| 5 | [`consumer/handlers/noise_filter_handler.py`](../consumer/handlers/noise_filter_handler.py) | Gürültü filtresi (147 satır) |
| 6 | [`consumer/handlers/keyword_tagger_handler.py`](../consumer/handlers/keyword_tagger_handler.py) | Etiketleme handler'ı |
| 7 | [`consumer/handlers/role_enricher_handler.py`](../consumer/handlers/role_enricher_handler.py) | Rol işaretçisi handler'ı (116 satır) |
| 8 | [`producer/data_templates.py`](../producer/data_templates.py) | Log şablonları + `generate_log_line()` (227 satır) |
| 9 | [`producer/log_producer.py`](../producer/log_producer.py) | Producer ana döngü (211 satır) |
| 10 | [`producer/log_event_handler.py`](../producer/log_event_handler.py) | Watchdog → kuyruk yönlendirme (116 satır) |
| 11 | [`consumer/Dockerfile`](../consumer/Dockerfile) | Docker build yapılandırması (30 satır) |
| 12 | [`docker-compose.yml`](../docker-compose.yml) | Servis orkestrasyonu (48 satır) |

---

## 1. Tespit Edilen Hatalar (Kritiklik Sırasına Göre)

### BUG #1 [KRİTİK] — MetricsObserver Çıktı Formatı ile `_read_current_metrics()` Parser Uyumsuzluğu: `DIGER` ↔ `UNKNOWN`

**Etkilenen Dosyalar:**
- [`consumer/observer.py`](../consumer/observer.py:388) — MetricsObserver `DIGER:` olarak yazıyor
- [`tests/stress_test.py`](../tests/stress_test.py:480-482) — Parser `UNKNOWN` anahtarını bekliyor

**Kök Neden:** MetricsObserver 388. satırda seviye sayımını `DIGER: {self._counts['UNKNOWN']}` formatında yazar. Ancak `_read_current_metrics()` 480-482. satırlarda levels dict'i `'UNKNOWN': 0` anahtarıyla initialize eder ve 524-525. satırlarda `key in result['levels']` kontrolü yapar. `'DIGER'` anahtarı levels dict'inde bulunmadığı için değer **sessizce yutulur**.

**Etki:** UNKNOWN seviye dağılımı her zaman 0 görünür. `MetricsObserver._counts['UNKNOWN']` anahtarıyla sayım yapar ama `DIGER` etiketiyle yazar — semantik kopukluk.

**Düzeltme:** Parser tarafında `DIGER` → `UNKNOWN` eşleştirmesi eklenmeli VEYA MetricsObserver `UNKNOWN:` olarak yazmalı.

```python
# tests/stress_test.py _read_current_metrics() içinde, 524. satır civarı:
elif key == 'DIGER':
    result['levels']['UNKNOWN'] = value
```

---

### BUG #2 [KRİTİK] — `_inject_logs()` ile Consumer `read_queue()` Arasında Yarış Durumu (Race Condition)

**Etkilenen Dosyalar:**
- [`tests/stress_test.py`](../tests/stress_test.py:352-368) — `_inject_logs()` kuyruğa yazıyor
- [`consumer/log_processor.py`](../consumer/log_processor.py:154-167) — Consumer `r+` modunda açıp `readlines()` + `truncate(0)` yapıyor

**Kök Neden:** İki proses aynı `log_queue.txt` dosyasına eşzamanlı erişiyor:

1. Stress test `_inject_logs()` → `open(queue, 'a')` → döngüyle satır satır `write()` → her 100 satırda `flush()`
2. Consumer `read_queue()` → `open(queue, 'r+')` → `readlines()` → `truncate(0)`

**Yarış senaryosu:**

```
Zaman →
_inject_logs:   [write L1\n][write L2\n]...[write L50\n]...
read_queue:            [open r+] [fstat→st_size] [readlines→L1..L50] [truncate(0)]
_inject_logs:                                                         [write L51\n]... ← DOSYA 0 BAYT!
```

Consumer `truncate(0)` çağırdığında, `_inject_logs` henüz yazılmamış satırların buffer'daki kısmıyla birlikte **tüm dosya içeriği silinir**. `_inject_logs` `'a'` modunda olduğu için sonraki `write()` çağrıları dosya sonuna (0. bayt) eklenir, fakat truncate öncesi yazılmış satırlar kaybolur.

Ayrıca **kısmi satır (partial line) sorunu:** Consumer `readlines()` yaptığı sırada `_inject_logs` bir satırın ortasında olabilir. `readlines()` yalnızca `\n` ile biten tam satırları döndürür; yarım satır döndürülmez. Ancak `truncate(0)` yarım satırı da siler → veri kaybı.

**Etki:**
- Enjekte edilen log sayısı ile işlenen log sayısı arasında **kayıp** oluşur
- V1 doğrulaması (log kaybı) başarısız olur
- Özellikle LIGHT (1000 log) seviyesinde bile kayıp oranı %5-15'e çıkabilir

**Düzeltme Seçenekleri:**

| Seçenek | Yaklaşım | Karmaşıklık |
|---------|----------|-------------|
| A | `_inject_logs` sırasında Consumer'ı DURDUR (PID sinyali veya sentinel dosya) | Orta |
| B | Stress test, log'ları ÖNCE geçici dosyaya yazsın, sonra atomik olarak kuyruğa `os.rename()` ile taşısın | Düşük |
| C | Consumer `read_queue()`, truncate yerine sadece okuduğu satırları işaretlesin (offset takibi) | Orta |
| D | Stress test `_inject_logs` bitene kadar Consumer'ın `read_queue()` poll'unu engellesin (lock file) | Düşük |

**Önerilen:** Seçenek B (atomik rename) veya Seçenek D (`.lock` dosyası). En az invaziv değişiklik Seçenek B'dir.

---

### BUG #3 [YÜKSEK] — `_wait_for_completion()` Parametresini Kullanmıyor; Producer Müdahalesine Karşı Stabilizasyon Kırılgan

**Etkilenen Dosya:**
- [`tests/stress_test.py`](../tests/stress_test.py:379-454) — `_wait_for_completion(total_injected)` metodu

**Kök Neden:** Metod `total_injected` parametresini alır ancak **hiç kullanmaz**. Stabilizasyon mantığı yalnızca:
1. Kuyruk boyutunun 0 olmasını
2. MetricsObserver'daki `total_processed` sayacının 5 ardışık poll boyunca değişmemesini

bekler.

**Producer müdahalesi senaryosu:** Producer her 2-5 saniyede bir kuyruğa yeni log yazar (`producer/log_event_handler.py:82-99`). Bu durumda:
- Kuyruk boyutu > 0 → stabilizasyon sıfırlanır
- Producer'ın yazdığı log Consumer tarafından işlenir → `total_processed` artar → stabilizasyon sıfırlanır
- Producer yazmaya devam ettiği sürece stabilizasyon **hiç sağlanamayabilir** → timeout (600sn)

**Ek sorun:** Metod geri dönüş değeri olarak `final_processed` (mutlak sayaç) döndürür, ancak `run_level()` bu değeri **kullanmaz** — kendi `current_metrics - baseline` hesabını yapar (satır 263-266). Yani metodun dönüş değeri ölü koddur.

**Düzeltme:**
```python
def _wait_for_completion(self, total_injected: int, baseline_processed: int) -> Tuple[int, float]:
    """...
    Stabilizasyon: kuyruk boş VE (current_processed - baseline_processed) >= total_injected * 0.999
    """
    # Stabilizasyon koşuluna ek:
    test_processed = current_processed - baseline_processed
    if queue_size == 0 and test_processed >= total_injected * 0.999:
        if current_processed == last_processed:
            stable_count += 1
            if stable_count >= max_stable_iterations:
                break
```

---

### BUG #4 [YÜKSEK] — JsonLogObserver ve MetricsObserver Dosya Oluşturma Zamanlaması

**Etkilenen Dosya:**
- [`consumer/observer.py`](../consumer/observer.py:160-168) — `JsonLogObserver.__init__()` dosya oluşturmaz
- [`consumer/observer.py`](../consumer/observer.py:291-299) — `MetricsObserver.__init__()` dosya oluşturmaz
- [`tests/stress_test.py`](../tests/stress_test.py:571-582) — `_validate_outputs()` dosya varlığını kontrol eder

**Kök Neden:** `HtmlLogObserver` ve `CsvLogObserver` constructor'da `_write_header()` çağırarak çıktı dosyasını **hemen** oluşturur. Ancak `JsonLogObserver` ve `MetricsObserver` dosyayı yalnızca ilk `update()` çağrısında oluşturur.

**Etki:** Eğer bir test seviyesinde hiçbir log belirli bir role atanmazsa (örneğin tüm loglar DEBUG → SYS_YON ise DEV rolüne hiç log düşmez):
- `dev/logs.json` hiç oluşturulmaz
- V3-JSON doğrulaması `"Dosya bulunamadi"` hatası verir

Pratikte `generate_log_line()` tüm seviyeleri ürettiği için bu senaryo düşük olasılıklıdır, ancak edge case olarak mevcuttur.

**Düzeltme:** `JsonLogObserver.__init__()` ve `MetricsObserver.__init__()` metodlarına boş dosya oluşturma eklenmeli:

```python
# JsonLogObserver.__init__ içine:
self.output_file = os.path.join(self.output_dir, 'logs.json')
# Dosyayı hemen oluştur (boş)
if not os.path.exists(self.output_file):
    with open(self.output_file, 'w', encoding='utf-8') as f:
        pass
```

---

### BUG #5 [ORTA] — `_inject_logs()` İlk 100 Satırda `flush()` Yapmıyor

**Etkilenen Dosya:**
- [`tests/stress_test.py`](../tests/stress_test.py:362-366)

**Kök Neden:**
```python
if written % 100 == 0 and written > 0:
    f.flush()
```

`written > 0` koşulu, `written == 0` durumunda (daha hiç satır yazılmamışken) flush'ı engellemek için. Ancak ilk flush `written == 100` olduğunda gerçekleşir. Bu, ilk 100 satırın Python process buffer'ında beklediği anlamına gelir.

**Etki:** Consumer `read_queue()` ilk 100 satır yazılırken kuyruğu okursa, dosyada hiç veri göremez (buffer henüz diske yansımamıştır). Bu BUG #2'deki yarış durumu penceresini **genişletir**.

**Düzeltme:** İlk satırdan itibaren flush yapılmalı veya satır başına flush:
```python
f.write(log_line + '\n')
f.flush()  # Her satırdan sonra diske yansıt
```
Ya da en azından ilk flush koşulu düzeltilmeli:
```python
if written == 1 or written % 100 == 0:
    f.flush()
```

---

### BUG #6 [ORTA] — Doğrulama Kriterleri V7 ve V8 Her Zaman "Geçti" Sayılıyor

**Etkilenen Dosya:**
- [`tests/stress_test.py`](../tests/stress_test.py:588-594)

**Kök Neden:**
```python
# V7 ve V8 manuel kontrollerdir.
# Konsola uyarı basılır, hata sayılmaz.
logger.info("V7-V8 manuel kontroller: ...")
```

V7 (Consumer stabilitesi) ve V8 (Handler zincirinde hata) için `errors` listesine **hiçbir zaman** eleman eklenmez. Ancak `validations_total = 8` olarak sabitlenmiştir.

**Etki:** Consumer çökse veya handler zincirinde `Traceback` olsa bile doğrulama skoru **her zaman 8/8** görünür. Bu, testin güvenilirliğini ciddi şekilde zedeler — yeşil test illüzyonu.

**Düzeltme:** V7 için `docker-compose ps` çıktısı parse edilerek veya Consumer PID kontrolü yapılarak otomatik doğrulama eklenmeli. V8 için Consumer log'ları taranmalı:

```python
# V7: Consumer stabilitesi
import subprocess
result = subprocess.run(['docker-compose', 'ps', '--format', 'json'], capture_output=True, text=True)
if 'log_consumer' not in result.stdout or 'Up' not in result.stdout:
    errors.append("V7-CONSUMER: Consumer ayakta degil veya cokmus olabilir")

# V8: Handler zinciri hata kontrolü
try:
    with open(os.path.join(self.log_dir, 'consumer.log'), 'r') as f:
        log_content = f.read()
    if 'Traceback' in log_content or 'ERROR' in log_content:
        errors.append("V8-HANDLER: Consumer loglarinda hata tespit edildi")
except FileNotFoundError:
    pass  # Log dosyasi yoksa kontrol edilemez
```

---

### BUG #7 [DÜŞÜK-ORTA] — `_read_current_metrics()` Parser'ı İki Nokta (Colon) Bazlı Tokenization'da Kırılgan

**Etkilenen Dosya:**
- [`tests/stress_test.py`](../tests/stress_test.py:499-528)

**Kök Neden:** Parser `line.split(':')` ile anahtar-değer ayrıştırması yapar. MetricsObserver çıktısındaki `(Toplam etiket: 15)` satırı şu şekilde işlenir:
```python
parts = line.split(':')  # ['  (Toplam etiket', ' 15)']
key = '(Toplam etiket'
value = int(' 15)')     # ValueError → continue (şans eseri kurtuluyor)
```

**Etki:** Şu an için `ValueError` sayesinde sorun yok, ancak format değişirse veya `(Toplam etiket: 15)` yerine `Toplam etiket: 15` yazılırsa parser bu satırı etiket sayımı olarak yanlış yorumlar.

**Düzeltme:** Parantezli satırlar `continue` ile atlanmalı:
```python
if '(' in line or ')' in line:
    continue
```

---

### BUG #8 [DÜŞÜK] — `run_all_levels()` Seviyeler Arası 5 Saniye Soğuma Yetersiz

**Etkilenen Dosya:**
- [`tests/stress_test.py`](../tests/stress_test.py:213-216)

**Kök Neden:** Producer her 2-5 saniyede bir log üretir. Seviyeler arası 5 saniye soğuma süresi içinde Producer'ın kuyruğa yazdığı log(lar), bir sonraki seviyenin `_clear_queue()` çağrısıyla silinebilir. Ya da tam tersi, soğuma süresince Consumer bu Producer log'unu işler ve bir sonraki baseline'a dahil olur.

**Etki:** Seviyeler arası metrik kayması — MEDIUM ve HEAVY seviyelerinin `total_processed` değerleri ±1-2 log sapabilir. Test sonuçlarını anlamlı derecede etkilemez ancak deterministik değildir.

**Düzeltme:** Test sırasında Producer geçici olarak durdurulmalı:
```bash
docker-compose stop producer
# ... test çalıştır ...
docker-compose start producer
```
Veya stress test başlangıcında Producer konteynerine `SIGSTOP` gönderilmeli.

---

### BUG #9 [DÜŞÜK] — `_read_current_metrics()` Her Çağrıda Dosyayı Baştan Okuyor; Performans

**Etkilenen Dosya:**
- [`tests/stress_test.py`](../tests/stress_test.py:460-533)

**Kök Neden:** `_wait_for_completion()` döngüsü her 0.5 saniyede bir `_read_current_metrics()` çağırır. Bu metod her seferinde `metrics.txt` dosyasını baştan açar, okur, kapatır. HEAVY testte (~4 dakika, ~480 poll) bu 480 dosya açma/kapama işlemi yapar.

**Etki:** Performans etkisi ihmal edilebilir düzeyde. Ancak dosya sistemi üzerinde gereksiz yük.

**Düzeltme:** Dosya değişiklik zamanı (`os.path.getmtime`) kontrolü ile yalnızca değiştiğinde yeniden okunabilir.

---

### BUG #10 [DÜŞÜK] — `generate_log_line()` Fallback'i Sabit Veri Üretiyor, Dedup Filtresine Takılabilir

**Etkilenen Dosya:**
- [`tests/stress_test.py`](../tests/stress_test.py:55-69)

**Kök Neden:** Producer modülü import edilemezse kullanılan fallback `generate_log_line()`, **4 sabit şablondan** rastgele seçim yapar:

```python
templates = [
    "[INFO] Test log mesaji. TC: 12345678901, E-posta: test@example.com",
    "[WARN] Test uyari mesaji. Kart: 4532-7891-2345-6789, Telefon: 0532 123 45 67",
    "[ERROR] Test hata mesaji. TC: 98765432109, E-posta: hata@test.com",
    "[DEBUG] Test debug mesaji. Kullanici: 56789012345, Kart: 1111-2222-3333-4444",
]
```

**Etki:** `NoiseFilterHandler` 60 saniye içinde aynı mesajın 5'ten fazla tekrarını gürültü sayar (`max_duplicates=5`). 1000 log'da her şablon ortalama 250 kez seçilir → **tüm fallback log'ları dedup filtresine takılır** → `total_noise_filtered` ≈ 1000, `total_processed` ≈ 0 → throughput sıfır → V6 başarısız.

**Düzeltme:** Fallback üreteci de tıpkı `data_templates.generate_log_line()` gibi rastgele TC/KK/Tel/Eposta ile çeşitlendirilmeli:

```python
def generate_log_line() -> str:
    import random
    tc = str(random.randint(10000000000, 99999999999))
    kart = f"{random.randint(1000,9999)}-{random.randint(1000,9999)}-{random.randint(1000,9999)}-{random.randint(1000,9999)}"
    tel = f"05{random.randint(10,99)} {random.randint(100,999)} {random.randint(10,99)} {random.randint(10,99)}"
    eposta = f"kullanici{random.randint(1,9999)}@ornek.com"
    templates = [
        f"[INFO] Kullanici girisi basarili. TC: {tc}, E-posta: {eposta}",
        f"[WARN] Supheli islem. Kart: {kart}, Telefon: {tel}",
        f"[ERROR] Dogrulama hatasi. TC: {tc} ile E-posta: {eposta} eslesmiyor",
        f"[DEBUG] Session olusturuldu. Kullanici: {tc}, Kart son 4: {kart[-4:]}",
    ]
    ts = datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")
    return f"{ts} {random.choice(templates)}"
```

---

## 2. Hata Özet Tablosu

| ID | Kritiklik | Kısa Açıklama | Dosya | Satır |
|----|-----------|---------------|-------|-------|
| **B1** | 🔴 KRİTİK | `DIGER` ↔ `UNKNOWN` anahtar uyuşmazlığı — UNKNOWN sayımı her zaman 0 | [`tests/stress_test.py`](../tests/stress_test.py) | 480-482, 524-525 & [`observer.py`](../consumer/observer.py) | 388 |
| **B2** | 🔴 KRİTİK | `_inject_logs()` ile Consumer `read_queue()` arasında yarış durumu (truncate veri kaybı) | [`tests/stress_test.py`](../tests/stress_test.py) | 352-368 & [`log_processor.py`](../consumer/log_processor.py) | 154-167 |
| **B3** | 🟠 YÜKSEK | `_wait_for_completion(total_injected)` parametreyi kullanmıyor; Producer varken timeout riski | [`tests/stress_test.py`](../tests/stress_test.py) | 379-454 |
| **B4** | 🟠 YÜKSEK | JsonLogObserver ve MetricsObserver constructor'da dosya oluşturmuyor → V3/V5 false-negative | [`observer.py`](../consumer/observer.py) | 160-168, 291-299 |
| **B5** | 🟡 ORTA | `_inject_logs()` ilk 100 satır flush yapmıyor → yarış penceresi genişliyor | [`tests/stress_test.py`](../tests/stress_test.py) | 362-366 |
| **B6** | 🟡 ORTA | V7 ve V8 doğrulamaları ölü kod — her zaman geçti sayılıyor | [`tests/stress_test.py`](../tests/stress_test.py) | 588-594 |
| **B7** | 🟢 DÜŞÜK | `_read_current_metrics()` colon-split parser'ı kırılgan | [`tests/stress_test.py`](../tests/stress_test.py) | 499-528 |
| **B8** | 🟢 DÜŞÜK | Seviyeler arası 5sn soğuma Producer müdahalesine açık | [`tests/stress_test.py`](../tests/stress_test.py) | 213-216 |
| **B9** | 🟢 DÜŞÜK | `_wait_for_completion()` her poll'da dosyayı baştan okuyor | [`tests/stress_test.py`](../tests/stress_test.py) | 460-533 |
| **B10** | 🟢 DÜŞÜK | Fallback `generate_log_line()` 4 sabit şablon → dedup filtresi tümünü yer | [`tests/stress_test.py`](../tests/stress_test.py) | 55-69 |

---

## 3. Debug Ajanı Görev Dağılımı

### Ajan D1: Parser Düzeltmeleri (B1, B7)

**Sorumluluk:** [`tests/stress_test.py`](../tests/stress_test.py) dosyasındaki `_read_current_metrics()` metodunu düzelt.

**Yapılacaklar:**
1. `DIGER` anahtarını `UNKNOWN`'a eşle (B1)
2. Parantez içeren satırları atla (B7)
3. `(Toplam etiket: N)` satırının güvenli şekilde atlanmasını sağla

**Değişiklik:** [`tests/stress_test.py`](../tests/stress_test.py) 499-528 arası

---

### Ajan D2: Yarış Durumu Düzeltmesi (B2, B5, B8)

**Sorumluluk:** Stress test ile Consumer arasındaki kuyruk yarış durumunu gider.

**Yapılacaklar:**
1. **B2 için:** Stress test log'ları atomik olarak enjekte et. İki alternatif:
   - **Seçenek A (önerilen):** `_inject_logs()` tüm satırları geçici bir `.tmp` dosyasına yazsın, bitince `os.rename()` ile kuyruk dosyasına taşısın
   - **Seçenek B:** `.lock` dosyası mekanizması — stress test yazarken Consumer beklemede kalsın
2. **B5 için:** `_inject_logs()` her satırda flush yapsın veya atomik yazma stratejisi bu sorunu da çözsün
3. **B8 için:** Test başlangıcında `docker-compose stop producer` komutunu `subprocess` ile çağır, test bitince `docker-compose start producer`

**Değişiklikler:**
- [`tests/stress_test.py`](../tests/stress_test.py) `_inject_logs()` metodu — atomik yazma
- [`tests/stress_test.py`](../tests/stress_test.py) `run_all_levels()` — Producer durdur/başlat

---

### Ajan D3: Stabilizasyon ve Doğrulama Düzeltmeleri (B3, B6)

**Sorumluluk:** [`tests/stress_test.py`](../tests/stress_test.py) dosyasındaki `_wait_for_completion()` ve `_validate_outputs()` metodlarını düzelt.

**Yapılacaklar:**
1. **B3 için:** `_wait_for_completion()` — `total_injected` parametresini stabilizasyon koşuluna ekle; `baseline_processed` parametresi ekle
2. **B6 için:** V7 ve V8'i otomatik doğrulamaya çevir (Consumer PID/durum kontrolü, log tarama)

**Değişiklikler:**
- [`tests/stress_test.py`](../tests/stress_test.py) `_wait_for_completion()` — satır 379-454
- [`tests/stress_test.py`](../tests/stress_test.py) `_validate_outputs()` — satır 539-603

---

### Ajan D4: Observer Dosya Oluşturma Düzeltmesi (B4)

**Sorumluluk:** [`consumer/observer.py`](../consumer/observer.py) dosyasındaki `JsonLogObserver` ve `MetricsObserver` constructor'larını düzelt.

**Yapılacaklar:**
1. `JsonLogObserver.__init__()` — boş `logs.json` dosyasını oluştur
2. `MetricsObserver.__init__()` — boş `metrics.txt` dosyasını oluştur

**Değişiklik:** [`consumer/observer.py`](../consumer/observer.py) 160-168 ve 291-299 arası

---

### Ajan D5: Fallback Log Üreteci Düzeltmesi (B10)

**Sorumluluk:** [`tests/stress_test.py`](../tests/stress_test.py) dosyasındaki fallback `generate_log_line()` fonksiyonunu düzelt.

**Yapılacaklar:**
1. Sabit veriler yerine rastgele TC/KK/Tel/Eposta üret
2. En az 4 farklı seviye şablonu koru
3. Dedup filtresine takılmayacak kadar çeşitlilik sağla

**Değişiklik:** [`tests/stress_test.py`](../tests/stress_test.py) 55-69 arası

---

### Ajan D6: Performans ve Kod Kalitesi (B9)

**Sorumluluk:** Gereksiz dosya okumalarını azalt.

**Yapılacaklar:**
1. `_read_current_metrics()` — `mtime` önbellekleme ekle (opsiyonel, düşük öncelikli)

**Değişiklik:** [`tests/stress_test.py`](../tests/stress_test.py) 460-533 arası (opsiyonel)

---

### Ajan D7: Entegrasyon Testi ve Manuel Doğrulama

**Sorumluluk:** Tüm düzeltmeler sonrası sistemi test et.

**Yapılacaklar:**
1. `docker-compose up --build` ile sistemi başlat
2. `docker exec log_consumer python tests/stress_test.py --quick` ile LIGHT test çalıştır
3. Tüm doğrulama kriterlerini (V1-V8) kontrol et
4. JSON raporu geçerliliğini doğrula
5. TXT raporu okunabilirliğini doğrula
6. Producer durdurma/başlatma akışını test et
7. Tüm seviyeleri (LIGHT, MEDIUM, HEAVY) test et

---

## 4. Bağımlılık Grafiği

```mermaid
flowchart TD
    D1[D1: Parser duzeltmeleri B1+B7] --> D7[D7: Entegrasyon testi]
    D2[D2: Yarış durumu B2+B5+B8] --> D7
    D3[D3: Stabilizasyon B3+B6] --> D7
    D4[D4: Observer B4] --> D7
    D5[D5: Fallback B10] --> D7
    D6[D6: Performans B9] --> D7
```

D1-D6 **paralel** çalışabilir. D7 tüm düzeltmelerden sonra başlar.

---

## 5. Risk Değerlendirmesi

| Risk | Olasılık | Etki | Azaltma |
|------|----------|------|---------|
| Atomik rename sonrası Consumer offset takibi bozulur | Düşük | Orta | `_last_position` sıfırlama testi yapılacak |
| Producer durdurma/başlatma Docker Compose hata verir | Düşük | Düşük | Try/except ile graceful handling; hata durumunda test devam eder (sadece uyarı) |
| V7/V8 otomatik doğrulama Docker context'inde çalışmaz | Orta | Düşük | Fallback: ortam değişkeniyle manuel moda geçiş |
| Fallback üreteci yeterli çeşitlilik sağlamaz | Düşük | Orta | 4 değil 15+ şablon kullanılacak |

---

## 6. Önerilen Düzeltme Sırası

1. **Önce B1** (parser) — diğer tüm metriklerin doğru okunması için temel
2. **Sonra B2+B5** (yarış durumu) — veri bütünlüğü için kritik
3. **Sonra B3+B6** (stabilizasyon + doğrulama) — test güvenilirliği
4. **Sonra B4** (observer) — false-negative doğrulama
5. **Sonra B10** (fallback) — edge case koruması
6. **Son olarak B8+B9** (soğuma + performans) — nice-to-have

---

*Hazırlayan: Baş Mimar (Architect Mode)*  
*Tarih: 2026-05-20*  
*Referans: [`plans/stress-test-implementation-plan.md`](stress-test-implementation-plan.md)*
