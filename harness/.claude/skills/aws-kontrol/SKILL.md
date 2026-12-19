---
name: aws-kontrol
description: Jobify'ın AWS altyapısını salt okunur kontrol eder (make check → tools/aws-kontrol.sh), başarısız satırları yorumlar ve düzeltme önerir. Altyapıyla ilgili bir soru veya hata olduğunda, dağıtımdan önce ve sonra kullan. Kaynak oluşturmaz, değiştirmez.
---

# AWS kontrolü

## Çalıştır
1. `make check` çalıştır; 1–2 dakika sürer. Belirli bir etiketi doğrulamak için `make check TAG=<etiket>` kullan.
2. Önce özet satırına bak: `N geçti, N başarısız, N uyarı`.
3. Bana yalnız ✗ ve ! satırlarını, bulundukları bölüm adıyla göster. ✓ satırlarını listeleme.

## Yorumla
Her ✗ satırı için olası nedeni ve kontrol komutunu yaz. Komutlar settings'te serbest olan salt okunur komutlardan seçilir.

| Bölüm / belirti | Olası neden | Bakılacak yer |
|---|---|---|
| Kimlik: hesap yanlış veya boş | Profil yok ya da kimliğin süresi dolmuş | Bana söyle. `aws configure` yasak, kimliği ben düzeltirim. |
| DynamoDB/S3/SQS/SNS kaynağı yok veya ayarı farklı | Terraform ile kod arasında sapma (drift) | `make plan`; fark varsa `infra-change` skill'i |
| IAM `implicitDeny` | `infra/iam.tf`'te eksik eylem ya da ARN | Simülatördeki eylem ve kaynak → `iam.tf`'teki ilgili policy |
| ECS running 0 / desired 0 | `*_desired_count = 0` (maliyet için kapalı) ya da task çöküyor | `aws ecs describe-services`, `aws logs tail /ecs/jobify-api --since 30m` |
| ECS etiket farklı | Dağıtım yarım kalmış ya da yanlış etiket kontrol ediliyor | `terraform -chdir=infra output image_tag`, ECR'daki etiketler |
| ALB/HTTP 5xx veya bağlantı yok | Target sağlıksız, task yok | `aws elbv2 describe-target-health`, API log'ları |
| ACM/DNS | NS delegasyonu (Yöncü) ya da sertifika doğrulaması | `aws route53 list-resource-record-sets`, `aws acm describe-certificate` |
| Cognito: Terraform dışı pool uyarısı | Eski, konsoldan açılmış pool kalmış | Bana söyle; silmeyi ben yaparım. |
| Log'larda AccessDenied | IAM eksiği (yukarıdaki IAM satırıyla birlikte değerlendir) | İlgili log satırı → `iam.tf` |

- Servisler bilerek kapalıysa (desired 0), ECS/HTTP ✗'lerini "beklenen" diye ayır ve bunu açıkça yaz.
- Yorumun kesin değil tahminse "muhtemelen" de; komut çıktısıyla doğrula.

## Kurallar
- **Hiçbir şeyi düzeltmek için AWS'de değişiklik yapma** (CLI ya da konsol). Düzeltme Terraform'dan geçer: `infra-change` skill'i. Kimlik ve eski kaynak silme işleri bana kalır.
- Log satırlarını gösterirken e-posta, isim, token gibi kişisel verileri maskele.
- Script'i başarısız oldu diye düzenleme. Script yanlışsa bunu söyle; düzenlemesi ayrı bir iş.
