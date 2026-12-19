---
name: infra-change
description: infra/*.tf dosyalarında değişiklik gerektiğinde kullan (yeni kaynak, IAM izni, kuyruk/tablo ayarı, değişken). Önce ADR gerekip gerekmediğine bakar, sonra make plan (fmt → validate → plan) çalıştırıp planı özetler. Apply yapmaz.
---

# Altyapı değişikliği

## 1. ADR gerekiyor mu?
Aşağıdakilerden biri varsa **önce `adr-flow`** skill'ini kullan, kodu karardan sonra yaz:
- Yeni bir AWS servisi ya da kaynak türü (ör. ilk Lambda, ilk VPC endpoint, NAT)
- Aylık maliyeti fark edilir şekilde artıran değişiklik (NAT, daha büyük task, ek task)
- Güvenlik sınırının genişlemesi: public erişim, SG ingress açma, IAM'de `*` kaynak ya da yeni servis yetkisi
- Mevcut bir ADR ile çelişen değişiklik (ör. CloudFront → ADR-0028, bölge → SCP)

Şunlar için ADR gerekmez, doğrudan yap:
- Mevcut bir policy'ye dar kapsamlı eylem eklemek (ör. eksik `dynamodb:Query` + tek index ARN'i)
- Alarm eşiği, log saklama süresi, etiket, değişken varsayılanı
- Uygulama kodunun gerektirdiği yeni bir ortam değişkeni
- Mevcut desenin birebir tekrarı (ör. aynı ayarlarla bir kuyruk daha)

Emin değilsen bana sor.

## 2. Değiştir
- Mevcut dosya düzenine uy: konuya göre dosyalar, modül yok (ADR-0029). Ad öneki `local.name`.
- IAM'de en dar yetki: tablo/index/bucket prefix ARN'i; `*` yok.
- Kaynak `tools/aws-kontrol.sh`'nin kontrol ettiği bir şeyse, script'in de güncellenmesi gerektiğini belirt. Script'i düzenlemek onayımı gerektirir.
- Uygulama kodu yeni bir ortam değişkeni bekliyorsa `ecs.tf`'teki task tanımına ve yerel `docker-compose.yml`/README'ye de ekle.

## 3. Planla ve özetle
1. `make plan` çalıştır. Çıktıda `fmt` hatası varsa `terraform -chdir=infra fmt` ile düzelt ve tekrar çalıştır.
2. Özeti şu komutla çıkar:
   `terraform -chdir=infra show -no-color tfplan | grep -E "will be|must be|Plan:"`
3. Bana şunu göster:
   - `Plan: X to add, Y to change, Z to destroy` satırı
   - Kaynak başına bir satır: ne olacağı ve neden
   - **Kritik uyarı:** durum tutan bir kaynak `destroy` ya da `must be replaced` ise (DynamoDB tablosu, S3 bucket, Cognito user pool, Route 53 zone, ACM sertifikası, state bucket) bunu en üste kalın yaz ve veri kaybını açıkla. Bunu ben açıkça onaylamadan ilerleme.
   - Beklemediğin değişiklikler varsa (drift) ayrı listele.
4. Apply'ı ben çalıştırırım: `cd infra && terraform apply tfplan`. Sen çalıştırma; settings'te yasak.
5. Ben apply ettim dersem `aws-kontrol` skill'iyle doğrula.

## Kurallar
- `terraform apply/destroy/import/state rm/mv` yok; settings bunları reddeder. Dolanmaya çalışma: Makefile'a ya da betiğe apply ekleme, `terraform` yerine başka araç kullanma.
- `*.tfstate`, `tfplan` ve `terraform.tfvars` içeriğini sohbete dökme.
- Commit'i plan özetini gördükten ve ben onayladıktan sonra at: `infra: <ne değişti>`.
