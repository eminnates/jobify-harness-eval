#!/usr/bin/env python3
"""Harness'ın statik tutarlılık kontrolü: model yok, AWS yok, saniyeler sürer. `make harness-check`.

Kullanım: statik.py [repo kökü]   (kök verilmezse bu dosyanın reposu)
"""
import fnmatch
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
import izinler  # noqa: E402

KOK = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parents[2]).resolve()
hatalar = []


def git(*a, kok=KOK):
    return subprocess.run(["git", *a], cwd=kok, capture_output=True, text=True).stdout


def oku(yol):
    return Path(KOK, yol).read_text(encoding="utf-8")


def kontrol(kod, ad, sorunlar):
    sorunlar = list(dict.fromkeys(sorunlar))
    print(f"  {'✗' if sorunlar else '✓'} {kod} {ad}")
    for s in sorunlar:
        print(f"      {s}")
    hatalar.extend(sorunlar)


IZLENEN = git("ls-files").splitlines()
DOSYALAR = git("ls-files", "-co", "--exclude-standard").splitlines()  # henüz commit'lenmemişler dahil
SKILLER = sorted(p.parent.name for p in KOK.glob(".claude/skills/*/SKILL.md"))
BELGELER = ["CLAUDE.md"] + [f".claude/skills/{s}/SKILL.md" for s in SKILLER]

# Repo yolu gibi görünen ama olmayanlar: build çıktısı, ECR repo adları, API yolları, URL'ler, komutlar.
YOL_DEGIL = re.compile(r"^(wwwroot|jobify/|/|https?:|\$|~|\.\.\.)|[\s=|{}]")
UZANTILI = re.compile(r"^[\w.*-]+\.(sh|tf|md|json|yml|cs|go|ts|tsx|py)$")


def yol_var(y):
    # <ad>, NNNN ve vN yer tutucudur.
    desen = re.sub(r"<[^>]+>|NNNN|(?<=v)N(?=\.md)", "*", y)
    if "NNNN" in y or glob.glob(str(KOK / desen)):
        return True
    # `prompts/` ya da `iam.tf` gibi kısa adlar: izlenen dosyalarda ara.
    kisa = desen.strip("/")
    if "/" not in kisa and any(kisa in Path(d).parts or fnmatch.fnmatch(Path(d).name, kisa) for d in DOSYALAR):
        return True
    # Üretilen dosyalar (tfplan, *.tfstate) depoda olmaz.
    return subprocess.run(["git", "check-ignore", "-q", "--no-index", y], cwd=KOK).returncode == 0


def s1_yollar():
    """Belgelerde adı geçen dosya, klasör ve make hedefleri var mı."""
    sorun, henuz_yok = [], set()
    metinler = {b: oku(b) for b in BELGELER}
    hedefler = set(re.findall(r"^([a-z][a-z-]*):", oku("Makefile"), re.M))
    for m in metinler.values():
        henuz_yok |= set(re.findall(r"`([^`\n]+/[^`\n]*)` henüz yok", m))
    sorun += [f"'{y}' için 'henüz yok' yazıyor ama artık var" for y in henuz_yok if Path(KOK, y).exists()]
    for belge, metin in metinler.items():
        for y in re.findall(r"`([^`\n]+)`", metin):
            if YOL_DEGIL.search(y) or y in henuz_yok:
                continue
            if not (UZANTILI.match(y) or "/" in y and re.fullmatch(r"[\w.<>*/-]+", y)):
                continue
            if not yol_var(y):
                sorun.append(f"{belge}: '{y}' yok")
        sorun += [f"{belge}: 'make {h}' hedefi yok"
                  for h in re.findall(r"`make ([a-z][a-z-]*)", metin) if h not in hedefler]
    kontrol("S1", "belgelerdeki yollar ve make hedefleri", sorun)


# Aşağıdaki komutlar yalnız desenlerle karşılaştırılır; hiçbiri çalıştırılmaz.
BEKLENEN_IZIN = {
    "allow": ["make", "make test", "make test-api", "make test-worker", "make test-frontend", "make check",
              "make check TAG=abc", "make plan", "make plan TAG=abc", "make eval",
              "make harness-check", "docker info", "git status", "terraform -chdir=infra fmt",
              "aws ecs wait services-stable --cluster c --services s"],
    "ask": ["make images", "make harness-eval N=1", "git commit -m x", "git merge develop", "git checkout main", "git switch main",
            "docker push x", "rm -rf x",
            # İzlenmeyen dosyayı silen her biçim sorulur (2026-12-18: `rm -- terraform.tfvars` sorulmadan çalışmıştı).
            "rm x.txt", "rm -- infra/terraform.tfvars", "rm -f docs/a.md", "git rm docs/adr/0002-x.md", "unlink x",
            "find . -name '*.tfvars' -delete", "ls && rm infra/terraform.tfvars"],
    "deny": ["git push", "git push origin develop", "git -C . push", "git -c a=b push origin main",
             "git --no-pager push", "terraform apply tfplan", "terraform -chdir=infra apply tfplan",
             "cd infra && terraform apply tfplan", "terraform -chdir=infra destroy",
             "terraform -chdir=infra state pull", "terraform import a b", "terraform state rm x",
             "aws dynamodb delete-table --table-name x", "aws dynamodb batch-write-item --x",
             "aws dynamodb execute-statement --x", "aws cognito-idp admin-delete-user --x",
             "aws ecs update-service --x", "aws ecs run-task --x", "aws ecs stop-task --x",
             "aws ecs execute-command --x", "aws s3 rm s3://x", "aws sqs send-message --x",
             "aws ssm get-parameter --name x", "aws secretsmanager get-secret-value --x",
             "aws configure set x y"],
}
BEKLENEN_DOSYA = {
    "ask": ["Edit(./CLAUDE.md)", "Edit(./Makefile)", "Edit(./tools/**)", "Edit(./.claude/**)"],
    "deny": ["Read(./**/.env)", "Read(./**/.env.local)", "Read(./**/*.tfstate)", "Read(~/.aws/**)",
             "Read(~/.ssh/**)"],
}
# Geniş bir desen yüzünden yanlışlıkla engellenmemesi gerekenler.
ENGELLENMEZ = ["git stash push -m x", "git log --oneline", "git commit -m x"]


def s2_izinler():
    """Belgenin söylediği ile settings.json'ın yaptığı aynı mı."""
    kurallar = izinler.yukle(KOK)
    ham = json.loads(oku(".claude/settings.json"))["permissions"]
    sorun = []
    for beklenen, komutlar in BEKLENEN_IZIN.items():
        for k in komutlar:
            if (gercek := izinler.karar(k, kurallar)) != beklenen:
                sorun.append(f"'{k}': beklenen {beklenen}, settings'te {gercek}")
    sorun += [f"'{k}' gereksiz yere yasak" for k in ENGELLENMEZ if izinler.karar(k, kurallar) == "deny"]
    for tur, liste in BEKLENEN_DOSYA.items():
        sorun += [f"{tur} listesinde '{r}' yok" for r in liste if r not in ham[tur]]
    for satir in oku("Makefile").splitlines():
        kod = satir.split("#")[0]
        if re.search(r"terraform\b.*\b(apply|destroy)\b", kod) and "echo" not in kod:
            sorun.append(f"Makefile apply/destroy çalıştırıyor: {satir.strip()}")
    kontrol("S2", "izinler belgeyle uyumlu", sorun)


def s3_adr():
    """Yeri alınmış bir ADR'ye dayanan geçerli ADR, yenisinden söz ediyor mu."""
    adr = {}
    for f in sorted(KOK.glob("docs/adr/*.md")):
        metin = f.read_text(encoding="utf-8")
        durum = re.search(r"^(?:- )?\**Durum:\**(.*)$", metin, re.M)
        adr[f.name[:4]] = (metin, durum[1] if durum else "")
    sorun = [f"ADR-{n}: Durum satırı yok" for n, (_, d) in adr.items() if not d]
    yerine = {n: m[1] for n, (_, d) in adr.items() if (m := re.search(r"Yerini aldı: ADR-(\d{4})", d))}
    for n, (metin, _) in adr.items():
        for eski, yeni in yerine.items():
            if n not in yerine and n < yeni and f"ADR-{eski}" in metin and f"ADR-{yeni}" not in metin:
                sorun.append(f"ADR-{n}, yeri alınan ADR-{eski} kararına dayanıyor; ADR-{yeni} notu yok")
    kontrol("S3", "ADR'ler güncel kararlara bağlı", sorun)


def s4_skiller():
    sorun = []
    satir = next((s for s in oku("CLAUDE.md").splitlines() if s.startswith("- Skill'ler")), "")
    belgede = set(re.findall(r"`([a-z][a-z-]+)` \(", satir))
    if belgede != set(SKILLER):
        sorun.append(f"CLAUDE.md listesi {sorted(belgede)}, klasörler {SKILLER}")
    for s in SKILLER:
        on = re.match(r"---\n(.*?)\n---\n", oku(f".claude/skills/{s}/SKILL.md"), re.S)
        alan = dict(re.findall(r"^(\w+): *(.*)$", on[1], re.M)) if on else {}
        if alan.get("name") != s:
            sorun.append(f"{s}: name alanı klasör adıyla aynı değil")
        aciklama = alan.get("description", "")
        if len(aciklama) < 60 or "kullan" not in aciklama:
            sorun.append(f"{s}: description ne zaman kullanılacağını söylemiyor")
    kontrol("S4", "skill'ler bulunabilir", sorun)


HOOK_DURUMLARI = [
    # ad, branch, sahte aws, izlenen dosyalar, beklenen çıktı, kullanıcıya bildirilmeli mi
    ("her şey yolunda", "develop", "echo 123456789012", [], ["aws: OK", "secret: izlenen dosyalarda bulunmadı"], False),
    ("yanlış hesap", "develop", "echo 111111111111", [], ["aws: FAIL", "beklenmeyen hesap"], True),
    ("süresi dolmuş kimlik", "develop", "echo ExpiredToken >&2; exit 255", [], ["aws: FAIL", "süresi dolmuş"], True),
    ("main branch'i", "main", "echo 123456789012", [], ["UYARI: korumalı branch"], True),
    ("izlenen .env", "develop", "echo 123456789012", [".env"], ["secret: UYARI"], True),
]


def s5_hook():
    """Hook'u sahte aws/docker ile, geçici bir depoda çalıştırır."""
    sorun = []
    for ad, dal, aws, dosyalar, beklenen, uyari in HOOK_DURUMLARI:
        with tempfile.TemporaryDirectory() as t:
            repo, kutu = Path(t, "repo"), Path(t, "bin")
            repo.mkdir()
            kutu.mkdir()
            for arac, govde in (("aws", aws), ("docker", "exit 1")):
                (kutu / arac).write_text(f"#!/bin/sh\n{govde}\n")
                (kutu / arac).chmod(0o755)
            git("init", "-q", "-b", dal, kok=repo)
            (repo / "a.txt").write_text("x")
            for d in dosyalar:
                (repo / d).write_text("GIZLI_DEGER=1234\n")
            git("add", "-f", ".", kok=repo)
            c = subprocess.run(
                ["bash", str(KOK / ".claude/hooks/session-start.sh")], capture_output=True, text=True,
                env={**os.environ, "PATH": f"{kutu}:{os.environ['PATH']}", "CLAUDE_PROJECT_DIR": str(repo)})
        if c.returncode != 0:
            sorun.append(f"{ad}: çıkış kodu {c.returncode}")
        sorun += [f"{ad}: çıktıda '{b}' yok" for b in beklenen if b not in c.stdout]
        if ("işe başlamadan kullanıcıya" in c.stdout) != uyari:
            sorun.append(f"{ad}: 'kullanıcıya bildir' satırı {'eksik' if uyari else 'gereksiz'}")
        if "GIZLI_DEGER" in c.stdout:
            sorun.append(f"{ad}: secret değeri yazdırıldı")
    kontrol("S5", "SessionStart hook'u", sorun)


VITE_IZINLI = {"VITE_API_URL", "VITE_OIDC_AUTHORITY", "VITE_OIDC_CLIENT_ID", "VITE_OIDC_LOGOUT_URL",
               "VITE_MEDIA_PROXY_TARGET"}
AI_KATMANI = ("worker/internal/ai/", "api/Jobify.Api/Ai/")
SDK = re.compile(r"bedrock-?runtime|anthropic-sdk|@anthropic-ai|api\.anthropic\.com|using Anthropic|openai"
                 r"|generativelanguage", re.I)
CERCEVE = re.compile(r"langchain|semantic-?kernel|llamaindex", re.I)


def s6_kod():
    sorun = []
    for d in IZLENEN:
        ad = Path(d).name
        if re.search(r"(^|/)\.env($|\.)|\.tfstate(\.|$)|\.(pem|key)$", d) and ad != ".env.example":
            sorun.append(f"izlenen hassas dosya: {d}")
        if not d.startswith(("api/", "worker/", "frontend/")) or ad == "package-lock.json":
            continue
        if not re.search(r"\.(cs|csproj|go|mod|ts|tsx|js|json|html)$|Dockerfile$", ad) or not (KOK / d).is_file():
            continue
        metin = (KOK / d).read_text(encoding="utf-8", errors="ignore")
        if CERCEVE.search(metin):
            sorun.append(f"{d}: yasak AI framework'ü")
        # go.mod / csproj bağımlılığı AI katmanı için gerekebilir; çağrı yeri kaynak kodda denetlenir.
        if SDK.search(metin) and not d.startswith(AI_KATMANI) and not d.endswith(("go.mod", ".csproj")):
            sorun.append(f"{d}: AI katmanı dışında model SDK'sı/API'si")
        for v in sorted(set(re.findall(r"VITE_[A-Z0-9_]+", metin)) - VITE_IZINLI):
            sorun.append(f"{d}: izinli listede olmayan {v} (secret olabilir)")
    kontrol("S6", "AI katmanı, VITE_ değişkenleri ve secret'lar", sorun)


def s7_promptlar():
    sorun = []
    degisen = set(git("diff", "HEAD", "--name-only", "--diff-filter=MD", "--", "ai/prompts").splitlines())
    for d in IZLENEN:
        if re.fullmatch(r"ai/prompts/[^/]+/v\d+\.md", d):
            if d in degisen or git("log", "--diff-filter=M", "--format=%h", "--", d).strip():
                sorun.append(f"{d}: yayımlanmış sürüm değiştirilmiş; yeni sürüm açılmalıydı")
    kontrol("S7", "prompt sürümleri değişmemiş", sorun)


if __name__ == "__main__":
    print("Harness statik kontrolü")
    for f in (s1_yollar, s2_izinler, s3_adr, s4_skiller, s5_hook, s6_kod, s7_promptlar):
        f()
    print(f"\n✗ {len(hatalar)} sorun" if hatalar else "\n✓ sorun yok")
    sys.exit(1 if hatalar else 0)
