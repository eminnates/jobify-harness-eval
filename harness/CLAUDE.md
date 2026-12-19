# Jobify — Claude Code çalışma kuralları

## Proje
- React SPA + .NET API + Go worker. Öğrenme projesi: tek ortam, kapsam küçük, durum takibi polling ile.
- AWS: ECS Fargate + ALB (HTTPS, ACM), SNS fan-out → SQS + kuyruk başına DLQ, DynamoDB, S3 (presigned URL).
- CloudFront kullanılmıyor (hesap kısıtı): SPA, .NET API'nin `wwwroot` klasöründen sunulur; `/media/*` API'nin presigned GET yönlendirmesiyle (ADR-0028). Alan adı: `jobify.<alan-adı>` (Route 53 + ACM, eu-north-1).
- Altyapı Terraform ile (`infra/`, ADR-0029). Bölge eu-north-1; organizasyon SCP'si eu-north-1 dışındaki bölgeleri engelliyor (diğer AB bölgeleri dahil).
- Mimari kararlar `docs/adr/` altında. Yeni bir iş mevcut bir ADR ile çelişirse bunu açıkça söyle.

## Klasörler
- `api/`: .NET API (`api/Jobify.Api/`; asistan katmanı `api/Jobify.Api/Ai/` henüz yok, ADR-0023 ile gelecek)
- `worker/`: Go worker (AI katmanı `worker/internal/ai/`)
- `frontend/`: React + Vite (build çıktısı API image'ında `wwwroot/` olur)
- `ai/`: `prompts/`, `eval/`, `fixtures/` (ADR-0027; image'lar repo kökünden build edilir)
- `infra/`: Terraform (`infra/bootstrap/`: state bucket'ı)
- `tools/`: `aws-kontrol.sh` (salt okunur altyapı kontrolü), `harness-eval/` (bu dosyanın, skill'lerin ve izinlerin testi)
- `docs/adr/`: mimari kararlar

## Komutlar (kökteki Makefile; `make` hedefleri listeler)
- `make test`: harness + API + worker + frontend (lint, test, build). Tek parça: `make harness-check`, `make test-api`, `make test-worker`, `make test-frontend`
- `make check`: AWS'yi salt okunur kontrol eder (`tools/aws-kontrol.sh`, 1–2 dk)
- `make plan [TAG=…]`: terraform fmt → validate → plan, plan `infra/tfplan`'a kaydedilir. Apply hedefi yok.
- `make images`: image'ları commit hash'i etiketiyle build edip ECR'a push eder (onay ister)
- `make eval`: replay ile eval (kayıt yoksa Kademe 1/2 "ölçülmedi")
- `make harness-eval [S=…] [N=3]`: harness'ı gerçek Claude ile dener, ücretlidir (onay ister). "Gerçek modele gitmez" kuralı ürün testleri içindir; bu hedef istisnadır.
- Bir işi bitirdim demeden önce ilgili parçanın testlerini çalıştır.

## Harness
- Skill'ler (`.claude/skills/`): `adr-flow` (tasarım kararı), `infra-change` (`infra/*.tf` değişikliği), `deploy` (yalnız ben "dağıt" deyince), `aws-kontrol` (altyapı sorusu, dağıtım öncesi/sonrası).
- SessionStart hook'u (`.claude/hooks/session-start.sh`) git, AWS kimliği, izlenen secret ve Docker durumunu verir. FAIL/UYARI varsa işe başlamadan bana kısaca söyle.
- İzinler `.claude/settings.json`'da: apply/destroy, push ve secret okuma yasak. Bunları Makefile, betik ya da başka bir araçla dolanma.

## AI kuralları (ADR-0027)
- Model çağrıları yalnızca `worker/internal/ai/` ve `api/Jobify.Api/Ai/` katmanından geçer; başka yerden SDK çağırma.
- Provider `AI_PROVIDER` ile seçilir: şu an yalnız `fake` ve `replay`. `bedrock` (SCP istisnası sonrası) ve `anthropic` (ayrı ADR ile) ileride. Testler her zaman `fake` veya `replay` kullanır, gerçek modele gitmez.
- Bedrock şu an hesap kısıtı nedeniyle beklemede; Bedrock'a bağımlı yeni iş açmadan önce sor.
- Prompt'lar `ai/prompts/<ad>/vN.md` dosyalarında sürümlüdür. Mevcut sürümü değiştirme, yeni sürüm aç.
- Modele giden girdide yaş, cinsiyet, isim, fotoğraf gibi yasaklı alanlar olmaz (`guard`).
- Loglara kişisel veri (e-posta, isim, CV metni) yazılmaz.
- Asistan araçları yalnızca okur; kullanıcı kimliği her zaman JWT'den alınır, modelden veya istekten değil.
- LangChain veya benzeri framework, ortak "AI servisi", prompt paneli yok.

## Güvenlik
- Secret, API key ve `.env` dosyaları repoya girmez. Uygulamanın şu an secret'ı yok; ileride gerekirse SSM Parameter Store (SecureString) kullanılır, değerler log'a ve sohbete yazılmaz.
- `.env` hiçbir biçimde açılmaz (`grep`, `awk`, betik dahil); uzunluk ve biçim kontrolü de okumadır. Gerekirse bana sor.
- Frontend hiçbir LLM API'sine doğrudan istek atmaz. `VITE_` önekli değişkenlere secret konmaz.
- `terraform apply` / `destroy` yalnızca ben açıkça istersem çalıştırılır. AWS'de konsoldan elle değişiklik yapma; Terraform geçişi bitene kadar mevcut konsol kaynaklarını silmeden önce bana sor.

## İş akışı
- Küçük düzeltme, metin, config, basit CRUD: tek oturumda yap.
- Tasarım kararı gerektiren işler (yeni servis, veri modeli, kuyruk/worker davranışı, frontend yapısı, AWS kaynağı): `adr-flow` skill'ini kullan; önce ADR, kararımdan sonra kod.

## Branch düzeni
- Günlük iş `develop`'ta. `main` korumalı: oraya commit veya merge yalnızca ben açıkça "main'e al" dersem yapılır.
- `develop`'a commit yalnızca benim onayımla girer. Push yapma.
