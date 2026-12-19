---
name: deploy
description: Kullanıcı "dağıt", "deploy et", "yeni sürümü çıkar" dediğinde kullan. Testleri çalıştırır, API ve worker image'larını commit hash'i etiketiyle build edip ECR'a push eder, terraform planını hazırlayıp özetler, apply'ı kullanıcıya bırakır, sonra aws-kontrol ile doğrular. Kendiliğinden başlatma.
---

# Dağıtım

Yalnız ben açıkça istediğimde başla.

## 1. Ön koşullar (biri tutmazsa dur ve söyle)
- `git status`: `develop`'ta ve çalışma ağacı temiz. Etiket commit hash'idir, commit edilmemiş kod imaja girmemeli.
- `make test` geçiyor. Kırmızıysa dağıtma.
- Docker çalışıyor (`docker info`). Çalışmıyorsa `sudo systemctl start docker` komutunu ben çalıştırırım.

## 2. Image'lar
- `make images` çalıştır. Etiket otomatik olarak `git rev-parse --short=8 HEAD` olur; çıktıdaki `Etiket:` satırını not et.
- Bu komut push ettiği için settings her seferinde onayımı sorar.
- Hata olursa (ECR login, build) hatayı göster ve dur. Tekrar denemeyi bana bırak.

## 3. Plan
- `make plan TAG=<etiket>` çalıştır, sonra özetle:
  `terraform -chdir=infra show -no-color tfplan | grep -E "will be|must be|Plan:"`
- **Beklenen plan:** 2 task definition yeniden oluşturulur (api, worker), 2 ECS servisi güncellenir. Sayılar aşağı yukarı `2 to add, 2 to change, 2 to destroy` olmalı (eski task definition revizyonları).
- Bundan başka bir değişiklik varsa (drift, başka kaynak) bunu en üstte ayrı listele ve dağıtımın bununla birlikte mi yapılacağını bana sor. Durum tutan bir kaynak replace/destroy oluyorsa kesinlikle dur.

## 4. Apply (ben yaparım)
Bana tam olarak şunu ver:
```
cd infra && terraform apply tfplan
```
(Claude Code içinden: `! cd infra && terraform apply tfplan`)
Sen çalıştırma; settings'te yasak. "Apply ettim" demem bekle.

## 5. Doğrula
1. Servislerin oturmasını bekle: `aws ecs wait services-stable --cluster jobify-cluster --services jobify-api jobify-worker` (birkaç dakika).
2. `make check TAG=<etiket>` → `aws-kontrol` skill'inin yorum kurallarıyla özetle.
3. Sonucu tek satırda ver: etiket, servis durumu, kontrol özeti.

## Geri alma
Yeni sürüm sağlıksızsa:
- ECS'in circuit breaker'ı otomatik geri döner; `describe-services` ile kontrol et.
- Elle geri dönmek için önceki etiketle `make plan TAG=<önceki>` hazırla, apply'ı yine bana bırak. Önceki etiketi şuradan bul: `aws ecr describe-images --repository-name jobify/api --query 'sort_by(imageDetails,&imagePushedAt)[-5:].imageTags'`.
- ECR'da yalnız son 5 image tutulur.

## Kurallar
- `docker push` ve `terraform apply`'ı Makefile dışından ya da başka bir yolla çalıştırma.
- `main`'den dağıtım yalnız ben açıkça istersem.
- Etiketi elle uydurma; her zaman commit hash'i kullan. `ALLOW_DIRTY=1` yalnız ben istersem.
