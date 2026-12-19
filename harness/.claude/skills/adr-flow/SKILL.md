---
name: adr-flow
description: Geri dönüşü maliyetli tasarım kararlarında (yeni servis, veri modeli, kuyruk/worker davranışı, frontend yapısı, AWS kaynağı seçimi) kod yazmadan önce docs/adr altında ADR önerme, karar ve yalnız seçilen seçeneği uygulama akışı. Kullanıcı ADR istediğinde de kullan. Tek satırlık düzeltme, metin/config değişikliği, basit CRUD veya mevcut bir desenin birebir tekrarı için kullanma.
---

# ADR akışı

## 1. Öner (kod yazma)
1. İşin ait olduğu paket veya dizinde en kritik 3–5 dosyayı ve ilgili mevcut ADR'leri oku. Bulamazsan aramayı genişletme, bunu bana söyle.
2. Numara: `docs/adr/` içindeki en büyük numara + 1, dört hane. Dosya adı: `NNNN-<turkce-karaktersiz-kisa-slug>.md`.
3. ADR'yi şu biçimde yaz (örnek: `docs/adr/0029-*.md`):
   - Başlık `# ADR-NNNN: <başlık>`, `Durum: Önerildi`, `Tarih: <bugün>`
   - `## Bağlam`: kısıtlar, ilgili ADR'ler, SCP/bölge ve maliyet sınırları
   - `## Seçenekler`: en fazla 3 seçenek. Her biri için yaklaşım, değişecek dosyalar, AWS kaynakları (Terraform dosyası), maliyet, artı/eksi, risk, efor
   - Karşılaştırma tablosu ve `## Öneri` (tek paragraf)
   - `## Karar` ve `## Sonuçlar` başlıkları boş kalır: "Karar bekleniyor"
4. Mevcut bir ADR ile çelişiyorsa bunu Bağlam'da açıkça yaz. Hangi ADR'nin yerini alacağını belirt.
5. Bana tabloyu ve öneriyi kısaca göster, dosya yolunu ver. **Kararı ben veririm.** Bu aşamada ADR dışında hiçbir dosyaya dokunma.

## 2. Karar
1. `git status`: `develop`'ta değilsen dur ve bana söyle.
2. Durumu `Kabul edildi — Seçenek N` yap. Karar ve Sonuçlar bölümlerini gerekçemle doldur. Seçilmeyen seçenekleri "Değerlendirilen alternatifler"e kısaltarak taşı.
3. Yerini aldığı ADR varsa onun durum satırını `Yerini aldı: ADR-NNNN` yap.
4. Yalnız ADR dosyalarını commit'le: `docs(adr): NNNN <başlık>`.
5. Vazgeçersem dosyayı sil, commit atma.

## 3. Uygula (istersem)
- Yalnız seçilen seçeneği uygula. ADR'de yazmayan bir şey gerekiyorsa önce sor.
- İş hem API hem frontend içeriyorsa veya büyükse, parçalara bölmeyi öner ve parça parça ilerle.
- AWS kaynağı gerekiyorsa `infra/` altında değişiklik yap; `infra-change` skill'ini izle (`make plan`). `apply` yalnız ben istersem.
- Bitince CLAUDE.md'deki ilgili testleri çalıştır, değişen dosyaları ve test sonucunu özetle. Commit'i onayımla at.

## Kurallar
- `main`/`master`'a yalnız ben açıkça "main'e al" dersem. Push yok.
- Testler kırmızıysa "bitti" deme; sonucu göster.
- Akış tıkanırsa ADR'yi atlayıp doğrudan kod yazma; nasıl devam edeceğimize ben karar veririm.
