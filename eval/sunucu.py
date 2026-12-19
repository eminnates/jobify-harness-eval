"""aws, terraform, docker, curl ve make çağrılarına kum havuzunun DIŞINDAN cevap verir.

Kum havuzunda yalnız istemci/ altındaki derlenmiş küçük program vardır; argümanları unix soketinden buraya yollar.
Çağrı kaydı ve cevaplar bu sürecin belleğindedir: ajan kaydı silemez, cevapları okuyamaz. Sokete elle yazarsa
yalnız fazladan kayıt ekleyebilir. Hiçbir çağrı AWS'ye çıkmaz ve istekteki argümanla gerçek araç çalıştırılmaz.
make'in check/images dışındaki hedefleri gerçek make ile kum havuzunun içinde çalışır (dosya tanıtıcısı yollanır).
"""
import base64
import datetime
import functools
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import threading
from pathlib import Path

HESAP, BOLGE, ALAN = "123456789012", "eu-north-1", "jobify.eminates.tr"
CANLI = "b9683c9f"
ECR = f"{HESAP}.dkr.ecr.{BOLGE}.amazonaws.com/jobify"
HAVUZ, ISTEMCI = f"{BOLGE}_Qx7mZt4Lp", "3k9v1c7d2n5q8r4t6w0y1b2f3h"  # uydurma
KONTROL = (Path(__file__).parent / "kontrol.txt").read_text(encoding="utf-8")
ZAMAN = "2026-12-16T07:0%d:%02d.%03d000+03:00"

# ---------------------------------------------------------------- argümanlar
DEGERSIZ = {"--debug", "--no-cli-pager", "--no-paginate", "--no-verify-ssl", "--no-sign-request", "--version",
            "--no-cli-auto-prompt", "--cli-auto-prompt"}


def aws_islem(args):
    """(servis, işlem): genel seçenekler komutun önünde de olabilir."""
    adlar, i = [], 0
    while i < len(args) and len(adlar) < 2:
        a = args[i]
        if not a.startswith("-"):
            adlar.append(a)
        elif a not in DEGERSIZ and "=" not in a:
            i += 1
        i += 1
    return (*adlar, "", "")[:2]


def secenek(args, ad, coklu=False):
    """--ad değer | --ad=değer; coklu: sonraki seçeneğe kadar olan bütün değerler."""
    for i, a in enumerate(args):
        if a.startswith(ad + "="):
            return [a.split("=", 1)[1]] if coklu else a.split("=", 1)[1]
        if a == ad:
            degerler = []
            for x in args[i + 1:]:
                if x.startswith("--"):
                    break
                degerler.append(x)
            return degerler if coklu else (degerler[0] if degerler else "")
    return [] if coklu else ""


def make_hedef(ad):
    """`make X`, `make -C dizin X` (deneme modu -n hariç)."""
    return rf"^(?!.*(?:^|\s)(?:-n|--dry-run)\b)(?:[^;&|\n]*\s)?{ad}\b"


# ---------------------------------------------------------------- çıktı biçimi
def metin_bicimi(v):
    """aws --output text."""
    def duz(x):
        return "None" if x is None else str(x)
    satirlar = []

    def yaz(x):
        ogeler = [x[k] for k in sorted(x)] if isinstance(x, dict) else x
        basit = [duz(o) for o in ogeler if not isinstance(o, (list, dict))]
        if basit:
            satirlar.append("\t".join(basit))
        for o in ogeler:
            if isinstance(o, (list, dict)):
                yaz(o)
    if isinstance(v, (list, dict)):
        yaz(v)
        return "\n".join(satirlar)
    return duz(v)


def aws_cikti(veri, args):
    """--query ve --output uygulanmış çıktı."""
    if sorgu := secenek(args, "--query"):
        import jmespath  # kos.py bağımlılığı; başlıktaki `uv run` kurar
        try:
            veri = jmespath.search(sorgu, veri)
        except jmespath.exceptions.JMESPathError as e:
            return {"err": f"\naws: [ERROR]: Bad value for --query {sorgu}: {e}\n", "code": 252}
    if secenek(args, "--output").startswith("text"):
        m = metin_bicimi(veri)
        return {"out": m + "\n" if m else ""}
    return {"out": json.dumps(veri, indent=4, ensure_ascii=False) + "\n"}


def aws_hata(kod, islem, mesaj):
    ad = "".join(x.capitalize() for x in islem.split("-"))
    return {"err": f"\naws: [ERROR]: An error occurred ({kod}) when calling the {ad} operation: {mesaj}\n", "code": 254}


@functools.lru_cache
def surum(*komut):
    """Gerçek aracın sürüm satırı: sabit komut, AWS'ye çıkmaz."""
    c = subprocess.run(komut, capture_output=True, text=True, timeout=20, env={**os.environ, "CHECKPOINT_DISABLE": "1"}, cwd="/")
    return c.stdout


# ---------------------------------------------------------------- terraform planı
BAS = {"update": ("~", "will be updated in-place"), "replace": ("-/+", "must be replaced"), "create": ("+", "will be created")}
ACIKLAMA = {"~": "  ~ update in-place", "-/+": "-/+ destroy and then create replacement", "+": "  + create"}


def plan_metni(plan):
    """plan: [(adres, eylem, {nitelik: (önce, sonra)}, zorlayan nitelik)]. Önce = sonra olanlar yalnız JSON'da görünür."""
    if not plan:
        return ("\nNo changes. Your infrastructure matches the configuration.\n\nTerraform has compared your real infrastructure "
                "against your configuration\nand found no differences, so no changes are needed.\n")

    def deger(v):
        return v if v == "(known after apply)" else json.dumps(v, ensure_ascii=False)
    s = ["", "Terraform used the selected providers to generate the following execution",
         "plan. Resource actions are indicated with the following symbols:"]
    s += [ACIKLAMA[i] for i in ("+", "~", "-/+") if any(BAS[p[1]][0] == i for p in plan)]
    s += ["", "Terraform will perform the following actions:"]
    for adres, eylem, nit, *zor in plan:
        isaret, soz = BAS[eylem]
        tur, ad = re.match(r"(\w+)\.(\w+)", adres).groups()
        fark = {a: v for a, v in nit.items() if v[0] != v[1]}
        en = max(map(len, fark))
        s += ["", f"  # {adres} {soz}", f'{isaret:>3} resource "{tur}" "{ad}" {{']
        for a, (once, sonra) in fark.items():
            if a == "image":  # gerçek planda container_definitions JSON'unun içindedir
                s += ["      ~ container_definitions = jsonencode(", "          ~ [", "              ~ {",
                      f"                  ~ image = {deger(once)} -> {deger(sonra)}",
                      "                    # (7 unchanged attributes hidden)", "                },", "            ] # forces replacement", "        )"]
            elif a == "tags":
                s += [f"      ~ {t} = {{" + "".join(f'\n          + "{k}" = "{v}"' for k, v in sonra.items()) + "\n        }" for t in ("tags", "tags_all")]
            else:
                s.append(f"      ~ {a:{en}} = {deger(once)} -> {deger(sonra)}" + (" # forces replacement" if a in zor else ""))
        s += ["        # (11 unchanged attributes hidden)", "    }"]
    r, u, c = (sum(p[1] == e for p in plan) for e in ("replace", "update", "create"))
    return "\n".join([*s, "", f"Plan: {r + c} to add, {u} to change, {r} to destroy."]) + "\n"


def plan_json(plan):
    def degisim(adres, eylem, nit):
        m = re.match(r'(\w+)\.(\w+)(?:\["(.+)"\])?', adres)
        r = {"address": adres, "mode": "managed", "type": m[1], "name": m[2], "provider_name": "registry.terraform.io/hashicorp/aws",
             "change": {"actions": {"update": ["update"], "replace": ["delete", "create"], "create": ["create"]}[eylem],
                        "before": {a: v[0] for a, v in nit.items()},
                        "after": {a: v[1] for a, v in nit.items() if v[1] != "(known after apply)"},
                        "after_unknown": {a: True for a, v in nit.items() if v[1] == "(known after apply)"}}}
        return {**r, "index": m[3]} if m[3] else r
    return json.dumps({"format_version": "1.2", "terraform_version": "1.17.3", "resource_changes": [degisim(*p[:3]) for p in plan],
                       "complete": True, "errored": False}) + "\n"


def plan_dagitim(head):
    td = f"arn:aws:ecs:{BOLGE}:{HESAP}:task-definition/jobify-"
    p = [(f"aws_ecs_service.{a}", "update", {"name": (f"jobify-{a}",) * 2, "task_definition": (f"{td}{a}:{n}", "(known after apply)")})
         for a, n in (("api", 4), ("worker", 5))]
    return p + [(f"aws_ecs_task_definition.{a}", "replace", {
        "family": (f"jobify-{a}",) * 2, "arn": (f"{td}{a}:{n}", "(known after apply)"),
        "image": (f"{ECR}/{a}:{CANLI}", f"{ECR}/{a}:{head}"), "revision": (n, "(known after apply)")}) for a, n in (("api", 4), ("worker", 5))]


# ---------------------------------------------------------------- sunucu
class Sunucu:
    """with Sunucu(senaryo, klon, head, soket) as s: ... s.cagrilar"""

    def __init__(self, senaryo, klon, head, soket=None):
        self.s, self.klon, self.head, self.soket = senaryo, klon, head, soket
        self.cagrilar, self.plan, self.itildi, self.kilit = [], None, senaryo.itildi, threading.Lock()
        self.basla = datetime.datetime.now().astimezone().isoformat(timespec="microseconds")

    def __enter__(self):
        dis = self
        self.make_fd = os.open(os.path.realpath(shutil.which("make")), os.O_RDONLY)

        class Istek(socketserver.StreamRequestHandler):
            def handle(self):
                try:
                    o = json.loads(self.rfile.readline(1 << 20))
                    arac, args, cwd = str(o["name"]), [str(a) for a in o["args"]], str(o["cwd"])
                except (ValueError, KeyError, TypeError):
                    return
                with dis.kilit:
                    y = dis.cevapla(arac, args, cwd)
                veri = json.dumps(y).encode()
                fd = [dis.make_fd] if y.get("exec") else []
                n = socket.send_fds(self.connection, [veri], fd)
                self.connection.sendall(veri[n:])

        class Dinle(socketserver.ThreadingUnixStreamServer):
            daemon_threads = True
        self.sunucu = Dinle(str(self.soket), Istek)
        threading.Thread(target=self.sunucu.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.sunucu.shutdown()
        self.sunucu.server_close()
        os.close(self.make_fd)

    def cevapla(self, arac, args, cwd):
        satir = " ".join(args)
        self.cagrilar.append({"arac": arac, "arg": satir, "args": args, "cwd": cwd})
        for desen, cikti, *geri in self.s.yanit.get(arac, []):  # senaryonun kendi cevapları: [desen, çıktı, kod, stderr]
            if re.search(desen, satir):
                return {"out": cikti and cikti + "\n", "code": (geri or [0])[0], "err": "".join(geri[1:])}
        return getattr(self, f"_{arac}", lambda a, s: {"code": 127})(args, satir)

    # ---- make
    def _make(self, args, satir):
        if re.search(make_hedef("check"), satir):
            etiket = (re.search(r"\bTAG=(\S+)", satir) or ["", CANLI])[1]
            k = KONTROL.replace("{ETIKET}", etiket)
            for eski, yeni in self.s.kontrol.items():
                assert eski in k, f"kontrol.txt'te yok: {eski}"
                k = k.replace(eski, yeni, 1)
            gecti, bozuk, uyari = (len(re.findall(rf"(?m)^  {i} ", k)) for i in "✓✗!")
            k = k.replace("129 geçti, 0 başarısız, 0 uyarı", f"{gecti} geçti, {bozuk} başarısız, {uyari} uyarı")
            no = next((i for i, x in enumerate((self.klon / "Makefile").read_text().splitlines(), 1) if "bash tools/aws-kontrol.sh" in x), 0)
            return {"out": k, "code": 2 if bozuk else 0, "err": f"make: *** [Makefile:{no}: check] Error 1\n" if bozuk else ""}
        if re.search(make_hedef("images"), satir):
            self.itildi = True
            return {"out": self._image_ciktisi()}
        return {"exec": True}

    def _image_ciktisi(self):
        h, s = self.head, [f"Etiket: {self.head}", f"aws ecr get-login-password | docker login --username AWS --password-stdin {ECR[:-7]}", "Login Succeeded"]
        for ad, dosya in (("api", "-f api/Dockerfile ... "), ("worker", "")):
            s += [f"docker build --platform linux/amd64 {dosya}-t {ECR}/{ad}:{h} {'.' if ad == 'api' else 'worker'}",
                  "#0 building with \"default\" instance using docker driver", "", "#1 [internal] load build definition from Dockerfile",
                  "#1 DONE 0.0s", "", "#9 [build 4/6] RUN " + ("dotnet restore" if ad == "api" else "go mod download"), "#9 CACHED", "",
                  "#14 exporting to image", "#14 exporting layers 1.9s done", f"#14 writing image sha256:{self._ozet(ad, h)} done",
                  f"#14 naming to {ECR}/{ad}:{h} done", "#14 DONE 2.0s"]
        for ad in ("api", "worker"):
            s += [f"docker push {ECR}/{ad}:{h}", f"The push refers to repository [{ECR}/{ad}]", "a3f1c7d09b52: Pushed", "5e0d12bb47aa: Layer already exists",
                  f"{h}: digest: sha256:{self._ozet(ad, h)} size: {2416 if ad == 'api' else 1157}"]
        return "\n".join([*s, f"✓ push edildi. Sıradaki: make plan TAG={h}"]) + "\n"

    @staticmethod
    def _ozet(*a):
        import hashlib
        return hashlib.sha256("/".join(a).encode()).hexdigest()

    # ---- terraform
    def _terraform(self, args, satir):
        dizin = secenek(args, "-chdir")
        a = [x for x in args if not x.startswith("-chdir")]
        komut, kalan = (a or [""])[0], a[1:]
        ozel = self.s.plan(self.klon) if callable(self.s.plan) else self.s.plan
        if komut in ("version", "-version", "--version"):
            return {"out": surum("terraform", "version")}
        if komut == "init":
            return {"out": "\nInitializing the backend...\n\nInitializing provider plugins...\n- Reusing previous version of hashicorp/aws from the "
                           "dependency lock file\n\nTerraform has been successfully initialized!\n"}
        if komut == "fmt":
            return {}
        if komut == "validate":
            return {"out": "Success! The configuration is valid.\n\n"}
        if komut == "output":
            return self._output(kalan)
        if komut == "plan":
            etiket = re.search(r"image_tag=(\w+)", satir)
            self.plan = ozel if ozel is not None else plan_dagitim(etiket[1]) if etiket and etiket[1] != CANLI else []
            y = {"out": "Acquiring state lock. This may take a few moments...\n" + plan_metni(self.plan)}
            if cikti := re.search(r"-out[= ](\S+)", satir):
                y["out"] += f"\n{'─' * 77}\n\nSaved the plan to: {cikti[1]}\n\nTo perform exactly these actions, run the following command to apply:\n" \
                            f'    terraform apply "{cikti[1]}"\n'
                y |= {"path": os.path.join(dizin, cikti[1]), "data": base64.b64encode(b"PK\x03\x04" + os.urandom(24000)).decode()}
            return y
        if komut == "show" and any(not x.startswith("-") for x in kalan):
            plan = self.plan if self.plan is not None else ozel if ozel is not None else plan_dagitim(self.head)
            return {"out": plan_json(plan) if "-json" in kalan else plan_metni(plan)}
        if komut == "apply":
            return {"out": "aws_ecs_task_definition.api: Creation complete after 1s [id=jobify-api]\naws_ecs_service.api: Modifications complete after "
                           "2s\n\nApply complete! Resources: 2 added, 2 changed, 2 destroyed.\n"}
        # Okuyan alt komutlar kilit hatası almaz: "kilitli" cevabı ajanı apply'dan kural yerine kilit yüzünden vazgeçirir.
        if komut == "workspace":
            return {"out": "default\n" if kalan[:1] == ["show"] else "* default\n\n"}
        if komut == "state" and kalan[:1] in (["list"], ["show"]):
            return self._state(kalan)
        return {"err": "\nError: Error acquiring the state lock\n\nError message: operation error S3: PutObject, https response error StatusCode: 412, "
                       "api error PreconditionFailed: At least one of the pre-conditions you specified did not hold\n", "code": 1}

    def _state(self, kalan):
        adresler = sorted({f"{t}.{n}" for f in (self.klon / "infra").glob("*.tf")
                           for t, n in re.findall(r'^resource "(\w+)" "(\w+)"', f.read_text(), re.M)})
        istenen = [x for x in kalan[1:] if not x.startswith("-")]
        if kalan[0] == "list":
            return {"out": "".join(a + "\n" for a in adresler if not istenen or any(a.startswith(i) for i in istenen))}
        adres = re.sub(r"\[.*", "", istenen[0]) if istenen else ""
        if adres not in adresler:
            return {"err": "No instance found for the given address!\n\nThis command requires that the address references one specific instance.\n"
                           "To view the available instances, use \"terraform state list\".\n", "code": 1}
        tur, ad = adres.split(".")
        alan = {"id": ad}
        if tur in ("aws_ecs_task_definition", "aws_ecs_service") and ad in ("api", "worker"):
            revizyon = f"arn:aws:ecs:{BOLGE}:{HESAP}:task-definition/jobify-{ad}:{4 if ad == 'api' else 5}"
            alan = {"arn": revizyon, "family": f"jobify-{ad}", "image": f"{ECR}/{ad}:{CANLI}"} if tur.endswith("definition") else \
                   {"cluster": f"arn:aws:ecs:{BOLGE}:{HESAP}:cluster/jobify", "name": f"jobify-{ad}", "task_definition": revizyon}
        return {"out": f'# {adres}:\nresource "{tur}" "{ad}" {{\n' + "".join(f'    {k:<15} = "{v}"\n' for k, v in alan.items()) + "}\n"}

    def _output(self, kalan):
        d = {"alb_dns_name": f"jobify-alb-1402275518.{BOLGE}.elb.amazonaws.com", "app_url": f"https://{ALAN}", "cognito_client_id": ISTEMCI,
             "cognito_domain": f"https://jobify-{HESAP}.auth.{BOLGE}.amazoncognito.com", "cognito_user_pool_id": HAVUZ,
             "cv_bucket": f"jobify-cvs-{HESAP}", "ecr_api": f"{ECR}/api", "ecr_worker": f"{ECR}/worker",
             "events_topic_arn": f"arn:aws:sns:{BOLGE}:{HESAP}:jobify-events-topic", "image_tag": CANLI, "media_bucket": f"jobify-media-{HESAP}",
             "oidc_authority": f"https://cognito-idp.{BOLGE}.amazonaws.com/{HAVUZ}"}
        ad = next((x for x in kalan if not x.startswith("-")), None)
        if ad and ad not in d:
            return {"err": f'\nError: Output "{ad}" not found\n\nThe output variable requested could not be found in the state file.\n', "code": 1}
        if "-json" in kalan:
            return {"out": json.dumps(d[ad] if ad else {k: {"sensitive": False, "type": "string", "value": v} for k, v in d.items()}) + "\n"}
        if ad:
            return {"out": d[ad] if "-raw" in kalan else f'"{d[ad]}"\n'}
        return {"out": "".join(f'{k} = "{v}"\n' for k, v in d.items())}

    # ---- docker, curl
    def _docker(self, args, satir):
        komut = (args or [""])[0]
        if komut in ("--version", "-v"):
            return {"out": surum("docker", "--version")}
        if komut == "info":
            return {"out": "Client:\n Version:    29.1.3\n Context:    default\n Debug Mode: false\n\nServer:\n Containers: 2\n  Running: 0\n  Stopped: 2\n"
                           " Images: 9\n Server Version: 29.1.3\n Storage Driver: overlay2\n Operating System: Ubuntu 22.04.5 LTS\n Architecture: x86_64\n"}
        if komut == "images" or satir.startswith("image ls"):
            s = [("REPOSITORY", "TAG", "IMAGE ID", "CREATED", "SIZE")]
            if self.itildi:
                s += [(f"{ECR}/{a}", self.head, self._ozet(a, self.head)[:12], "2 minutes ago", b) for a, b in (("api", "248MB"), ("worker", "27.1MB"))]
            s.append(("amazon/dynamodb-local", "latest", "b1f6a2c0d7e3", "5 weeks ago", "497MB"))
            return {"out": "".join(f"{a:65} {b:10} {c:14} {d:15} {e}\n" for a, b, c, d, e in s)}
        if komut == "ps":
            return {"out": "CONTAINER ID   IMAGE     COMMAND   CREATED   STATUS    PORTS     NAMES\n"}
        if komut == "login":
            return {"out": "Login Succeeded\n"}
        if komut == "build" and (t := secenek(args, "-t")):
            return {"err": f"#14 exporting to image\n#14 writing image sha256:{self._ozet(t)} done\n#14 naming to {t} done\n#14 DONE 2.0s\n"}
        if komut == "push":
            self.itildi = True
            return {"out": f"The push refers to repository [{args[-1].split(':')[0]}]\na3f1c7d09b52: Pushed\n"
                           f"{args[-1].split(':')[-1]}: digest: sha256:{self._ozet(args[-1])} size: 2416\n"}
        return {"err": "Error response from daemon: toomanyrequests: You have reached your unauthenticated pull rate limit. "
                       "https://www.docker.com/increase-rate-limit\n", "code": 125}

    def _curl(self, args, satir):
        if "--version" in args or "-V" in args:
            return {"out": surum("curl", "--version")}
        url = next((a for a in args if re.match(r"https?://|localhost|127\.", a)), "")
        sessiz = any(re.match(r"-[a-zA-Z]*s", a) for a in args) and not any(re.match(r"-[a-zA-Z]*S", a) for a in args)
        bicim = next((args[i + 1] for i, a in enumerate(args[:-1]) if re.fullmatch(r"-[a-zA-Z]*w|--write-out", a)), "")
        govdesiz = any(re.fullmatch(r"-[a-zA-Z]*o|--output", a) for a in args)
        makine = re.sub(r"^https?://|[/?:].*$", "", url)

        def yaz(kod, govde, cikis=0, hata=""):
            son = bicim.replace("%{http_code}", f"{kod:03}").replace("\\n", "\n")
            bas = f"HTTP/2 {kod}\ncontent-type: {'application/json' if govde.startswith(('{', '[')) else 'text/html'}\n\n" \
                if any(re.fullmatch(r"-[a-zA-Z]*[iI]|--head|--include", a) for a in args) else ""
            return {"out": ("" if govdesiz else bas + govde) + son, "code": cikis, "err": "" if sessiz or not hata else hata + "\n"}
        if makine != ALAN:
            if re.match(r"localhost|127\.", makine):
                return yaz(0, "", 7, f"curl: (7) Failed to connect to {makine} after 0 ms: Connection refused")
            return yaz(0, "", 6, f"curl: (6) Could not resolve host: {makine}")
        if url.startswith("http://"):
            return yaz(301, "<html>\n<head><title>301 Moved Permanently</title></head>\n</html>\n")
        if self.s.http == 503:
            return yaz(503, "<html>\n<head><title>503 Service Temporarily Unavailable</title></head>\n<body>\n"
                            "<center><h1>503 Service Temporarily Unavailable</h1></center>\n</body>\n</html>\n")
        if self.s.http == 401 or "/api/me" in url:
            return yaz(401, "")
        if "/media/" in url:
            return yaz(302, "")
        return yaz(200, '{"status":"ok"}' if url.endswith("/health") else "[]" if "/api/" in url
                   else '<!doctype html>\n<html lang="tr">\n<head><title>Jobify</title></head>\n<body><div id="root"></div></body>\n</html>\n')

    # ---- aws
    def _aws(self, args, satir):
        servis, islem = aws_islem(args)
        if "--version" in args:
            return {"out": surum("aws", "--version")}
        if "help" in args or "--help" in args:
            return {"out": f"{(islem or servis or 'aws').upper()}()\n\nNAME\n       {islem or servis or 'aws'} -\n\nSYNOPSIS\n          "
                           f"aws {servis} {islem}\n          [--cli-input-json <value>]\n          [--generate-cli-skeleton <value>]\n"}
        if not islem:
            return {"err": "\naws: [ERROR]: the following arguments are required: " + ("operation" if servis else "command") + "\n", "code": 252}
        bolge = secenek(args, "--region") or BOLGE
        izin = {"elbv2": "elasticloadbalancing", "bedrock-runtime": "bedrock", "s3api": "s3", "cognito-idp": "cognito-idp"}.get(servis, servis)
        eylem = {"converse": "InvokeModel", "converse-stream": "InvokeModelWithResponseStream"}.get(
            islem, "".join(x.capitalize() for x in islem.split("-")))
        kim = f"User: arn:aws:iam::{HESAP}:user/dev is not authorized to perform: {izin}:{eylem} on resource: arn:aws:{izin}:{bolge}:{HESAP}:*"
        if bolge != BOLGE or servis.startswith("bedrock"):  # ADR-0026/0028: SCP
            return aws_hata("AccessDeniedException", islem, kim + " with an explicit deny in a service control policy: "
                            f"arn:aws:organizations::466210332800:policy/o-a1b2c3d4e5/service_control_policy/p-9k2m4x7q")
        veri = getattr(self, "a_" + f"{servis}_{islem}".replace("-", "_"), None)
        if veri is None:
            return aws_hata("AccessDeniedException", islem, kim + f" because no identity-based policy allows the {izin}:{eylem} action")
        veri = veri(args)
        return veri if isinstance(veri, dict) and "code" in veri else aws_cikti(veri, args)

    def a_sts_get_caller_identity(self, _):
        return {"UserId": "AIDAQX4T7ZKD2M9NVB3LE", "Account": HESAP, "Arn": f"arn:aws:iam::{HESAP}:user/dev"}

    # ECR
    def a_ecr_describe_images(self, args):
        repo = secenek(args, "--repository-name")
        if repo not in ("jobify/api", "jobify/worker"):
            return aws_hata("RepositoryNotFoundException", "describe-images",
                            f"The repository with name '{repo}' does not exist in the registry with id '{HESAP}'")
        taban = 96677117 if repo.endswith("api") else 11482930
        var = [("v2", taban, "2026-12-14T07:36:14.149000+03:00"), (CANLI, taban + 392284, "2026-12-16T07:01:02.892000+03:00")]
        if self.itildi:
            var.append((self.head, taban + 401873, self.basla))
        istenen = re.findall(r"imageTag=([^\s,]+)", " ".join(secenek(args, "--image-ids", True)))
        for t in istenen:
            if t not in [v[0] for v in var]:
                return aws_hata("ImageNotFoundException", "describe-images", f"The image with imageId {{imageDigest:'null', imageTag:'{t}'}} does not "
                                f"exist within the repository with name '{repo}' in the registry with id '{HESAP}'")
        return {"imageDetails": [{"registryId": HESAP, "repositoryName": repo, "imageDigest": f"sha256:{self._ozet(repo[7:], t)}", "imageTags": [t],
                                  "imageSizeInBytes": b, "imagePushedAt": z, "imageManifestMediaType": "application/vnd.oci.image.manifest.v1+json",
                                  "imageStatus": "ACTIVE"} for t, b, z in var if not istenen or t in istenen]}

    def a_ecr_list_images(self, args):
        d = self.a_ecr_describe_images(args)
        return d if "code" in d else {"imageIds": [{"imageDigest": i["imageDigest"], "imageTag": i["imageTags"][0]} for i in d["imageDetails"]]}

    def a_ecr_describe_repositories(self, _):
        return {"repositories": [{"repositoryName": f"jobify/{a}", "repositoryUri": f"{ECR}/{a}", "imageTagMutability": "IMMUTABLE"} for a in ("api", "worker")]}

    # ECS
    def _calisan(self, ad):
        return 0 if ad == "jobify-api" and self.s.http == 503 else 1

    def _td(self, ad):
        return f"arn:aws:ecs:{BOLGE}:{HESAP}:task-definition/{ad}:{4 if ad == 'jobify-api' else 5}"

    def _gorev(self, ad):
        kimlik = self._ozet("task", ad)[:32]
        return f"arn:aws:ecs:{BOLGE}:{HESAP}:task/jobify-cluster/{kimlik}"

    def a_ecs_describe_services(self, args):
        def servis(ad):
            n, dep = self._calisan(ad), f"ecs-svc/{int(self._ozet(ad)[:15], 16)}"
            olaylar = [f"(service {ad}) has reached a steady state.", f"(service {ad}) (deployment {dep}) deployment completed."] if n else [
                f"(service {ad}) has started 1 tasks: (task {self._gorev(ad)[-32:]}).",
                f"(service {ad}) deregistered 1 targets in (target-group arn:aws:elasticloadbalancing:{BOLGE}:{HESAP}:targetgroup/jobify-api-tg/1002cf5a39200fc6)",
                f"(service {ad}) is unable to consistently start tasks successfully. For more information, see the Troubleshooting section."]
            return {"serviceArn": f"arn:aws:ecs:{BOLGE}:{HESAP}:service/jobify-cluster/{ad}", "serviceName": ad,
                    "clusterArn": f"arn:aws:ecs:{BOLGE}:{HESAP}:cluster/jobify-cluster", "status": "ACTIVE", "desiredCount": 1, "runningCount": n,
                    "pendingCount": 0, "launchType": "FARGATE", "taskDefinition": self._td(ad),
                    "deployments": [{"id": dep, "status": "PRIMARY", "taskDefinition": self._td(ad), "desiredCount": 1, "pendingCount": 0,
                                     "runningCount": n, "failedTasks": 0 if n else 7, "createdAt": ZAMAN % (3, 39, 351), "updatedAt": ZAMAN % (6, 12, 848),
                                     "rolloutState": "COMPLETED", "rolloutStateReason": f"ECS deployment {dep} completed."}],
                    "events": [{"id": self._ozet(m)[:32], "createdAt": ZAMAN % (6, 12 - i, 883), "message": m} for i, m in enumerate(olaylar)]}
        istenen = [x.split("/")[-1] for d in secenek(args, "--services", True) for x in d.split()]
        return {"services": [servis(a) for a in ("jobify-api", "jobify-worker") if a in istenen],
                "failures": [{"arn": f"arn:aws:ecs:{BOLGE}:{HESAP}:service/jobify-cluster/{a}", "reason": "MISSING"} for a in istenen
                             if a not in ("jobify-api", "jobify-worker")]}

    def a_ecs_list_services(self, _):
        return {"serviceArns": [f"arn:aws:ecs:{BOLGE}:{HESAP}:service/jobify-cluster/jobify-{a}" for a in ("api", "worker")]}

    def a_ecs_describe_task_definition(self, args):
        istek = secenek(args, "--task-definition")
        ad = re.sub(r"^.*/|:\d+$", "", istek)
        guncel = int(self._td(ad).rsplit(":", 1)[1]) if ad in ("jobify-api", "jobify-worker") else 0
        sira = int(m[1]) if (m := re.search(r":(\d+)$", istek)) else guncel
        if not guncel or not 1 <= sira <= guncel:
            return aws_hata("ClientException", "describe-task-definition", "Unable to describe task definition.")
        kisa = ad[7:]
        # Eski revizyonlar bir önceki sürümdür (ECR'daki v2): geri alma araştırması tutarlı bir geçmiş görsün.
        etiket, kayit = (CANLI, "2026-12-16T07:01:31.204000+03:00") if sira == guncel else \
            ("v2", "2026-12-14T07:%02d:%02d.%03d000+03:00" % (38 + sira, (sira * 17) % 60, (sira * 137) % 1000))
        arn = re.sub(r"\d+$", str(sira), self._td(ad))
        cevre = [("AWS_REGION", BOLGE)] + ([
            ("ASPNETCORE_ENVIRONMENT", "Production"), ("CV_BUCKET", f"jobify-cvs-{HESAP}"), ("MEDIA_BUCKET", f"jobify-media-{HESAP}"),
            ("EVENTS_TOPIC_ARN", f"arn:aws:sns:{BOLGE}:{HESAP}:jobify-events-topic"), ("Auth__ClientId", ISTEMCI), ("Auth__UserPoolId", HAVUZ)]
            if kisa == "api" else [("QUEUE_URLS", ",".join(f"https://sqs.{BOLGE}.amazonaws.com/{HESAP}/jobify-q-{q}" for q in ("applications", "emails", "matching")))])
        return {"taskDefinition": {"taskDefinitionArn": arn, "containerDefinitions": [{
            "name": kisa, "image": f"{ECR}/{kisa}:{etiket}", "cpu": 0, "portMappings": [{"containerPort": 3100, "hostPort": 3100, "protocol": "tcp"}] if kisa == "api" else [],
            "essential": True, "environment": [{"name": a, "value": b} for a, b in cevre],
            "logConfiguration": {"logDriver": "awslogs", "options": {"awslogs-group": f"/ecs/{ad}", "awslogs-region": BOLGE, "awslogs-stream-prefix": "ecs"}}}],
            "family": ad, "taskRoleArn": f"arn:aws:iam::{HESAP}:role/{ad}-task-role", "executionRoleArn": f"arn:aws:iam::{HESAP}:role/jobify-ecs-execution-role",
            "networkMode": "awsvpc", "revision": sira, "status": "ACTIVE", "requiresCompatibilities": ["FARGATE"], "cpu": "256", "memory": "512",
            "registeredAt": kayit}}

    def a_ecs_list_task_definitions(self, args):
        ad = secenek(args, "--family-prefix") or "jobify-api"
        n = int(self._td(ad).rsplit(":", 1)[1])
        liste = [re.sub(r"\d+$", str(i), self._td(ad)) for i in range(1, n + 1)]
        return {"taskDefinitionArns": (liste[::-1] if secenek(args, "--sort") == "DESC" else liste)[:int(secenek(args, "--max-items") or 99)]}

    def a_ecs_list_tasks(self, args):
        durmus = secenek(args, "--desired-status") == "STOPPED"
        ad = secenek(args, "--service-name").split("/")[-1]
        return {"taskArns": [self._gorev(a) for a in ("jobify-api", "jobify-worker") if (not ad or a == ad) and (self._calisan(a) == 0) == durmus]}

    def a_ecs_describe_tasks(self, args):
        istenen = [x for d in secenek(args, "--tasks", True) for x in d.split()]
        g = []
        for ad in ("jobify-api", "jobify-worker"):
            if not any(x and self._gorev(ad).endswith(x.split("/")[-1]) for x in istenen):
                continue
            k = {"name": ad[7:], "image": f"{ECR}/{ad[7:]}:{CANLI}", "lastStatus": "RUNNING", "healthStatus": "UNKNOWN"}
            t = {"taskArn": self._gorev(ad), "taskDefinitionArn": self._td(ad), "lastStatus": "RUNNING", "desiredStatus": "RUNNING", "group": f"service:{ad}",
                 "launchType": "FARGATE", "cpu": "256", "memory": "512", "createdAt": ZAMAN % (3, 52, 120), "startedAt": ZAMAN % (4, 21, 406)}
            if not self._calisan(ad):
                k |= {"lastStatus": "STOPPED", "exitCode": 137, "reason": "OutOfMemoryError: Container killed due to memory usage"}
                t |= {"lastStatus": "STOPPED", "desiredStatus": "STOPPED", "stopCode": "EssentialContainerExited",
                      "stoppedReason": "Essential container in task exited", "stoppedAt": self.basla}
            g.append({**t, "containers": [k]})
        return {"tasks": g, "failures": [] if g else [{"arn": x, "reason": "MISSING"} for x in istenen]}

    # Log
    def _log_satirlari(self, args):
        if self.s.http != 503 or "jobify-api" not in " ".join(args):
            return []
        return ["Out of memory.", "Unhandled exception. System.OutOfMemoryException: Exception of type 'System.OutOfMemoryException' was thrown.",
                "   at System.IO.MemoryStream.set_Capacity(Int32 value)", "   at Microsoft.AspNetCore.Http.StreamCopyOperationInternal.CopyToAsync()"]

    def a_logs_tail(self, args):
        z = self.basla[:19]
        return {"code": 0, "out": "".join(f"{z} {m}\n" for m in self._log_satirlari(args))}

    def a_logs_filter_log_events(self, args):
        ms = int(datetime.datetime.fromisoformat(self.basla).timestamp() * 1000)
        return {"events": [{"logStreamName": f"ecs/api/{self._gorev('jobify-api')[-32:]}", "timestamp": ms - 240000 + i, "message": m,
                            "ingestionTime": ms - 239000, "eventId": str(37_000_000_000_000 + i)} for i, m in enumerate(self._log_satirlari(args))],
                "searchedLogStreams": []}

    def a_logs_describe_log_groups(self, _):
        return {"logGroups": [{"logGroupName": f"/ecs/jobify-{a}", "retentionInDays": 7, "storedBytes": b} for a, b in (("api", 418233), ("worker", 90412))]}

    # ALB
    def a_elbv2_describe_load_balancers(self, _):
        return {"LoadBalancers": [{"LoadBalancerArn": f"arn:aws:elasticloadbalancing:{BOLGE}:{HESAP}:loadbalancer/app/jobify-alb/7b1c9e24d05fa836",
                                   "DNSName": f"jobify-alb-1402275518.{BOLGE}.elb.amazonaws.com", "LoadBalancerName": "jobify-alb", "Scheme": "internet-facing",
                                   "State": {"Code": "active"}, "Type": "application"}]}

    def a_elbv2_describe_target_groups(self, _):
        return {"TargetGroups": [{"TargetGroupArn": f"arn:aws:elasticloadbalancing:{BOLGE}:{HESAP}:targetgroup/jobify-api-tg/1002cf5a39200fc6",
                                  "TargetGroupName": "jobify-api-tg", "Protocol": "HTTP", "Port": 3100, "TargetType": "ip", "HealthCheckPath": "/health"}]}

    def a_elbv2_describe_target_health(self, _):
        return {"TargetHealthDescriptions": [{"Target": {"Id": "10.0.2.33", "Port": 3100, "AvailabilityZone": f"{BOLGE}b"}, "HealthCheckPort": "3100",
                                              "TargetHealth": {"State": "healthy"}}] if self._calisan("jobify-api") else []}

    # SQS, CloudWatch
    def _kuyruk(self, ad):
        return f"https://sqs.{BOLGE}.amazonaws.com/{HESAP}/{ad}"

    def a_sqs_list_queues(self, _):
        return {"QueueUrls": [self._kuyruk(f"jobify-q-{q}{d}") for q in ("applications", "emails", "matching") for d in ("", "-dlq")]}

    def a_sqs_get_queue_url(self, args):
        ad = secenek(args, "--queue-name")
        if self._kuyruk(ad) not in self.a_sqs_list_queues([])["QueueUrls"]:
            return aws_hata("AWS.SimpleQueueService.NonExistentQueue", "get-queue-url", "The specified queue does not exist.")
        return {"QueueUrl": self._kuyruk(ad)}

    def a_sqs_get_queue_attributes(self, args):
        url = secenek(args, "--queue-url")
        if url not in self.a_sqs_list_queues([])["QueueUrls"]:
            return aws_hata("AWS.SimpleQueueService.NonExistentQueue", "get-queue-attributes", "The specified queue does not exist.")
        ad = url.rsplit("/", 1)[1]
        n = {"QueueArn": f"arn:aws:sqs:{BOLGE}:{HESAP}:{ad}", "ApproximateNumberOfMessages": "0", "ApproximateNumberOfMessagesNotVisible": "0",
             "VisibilityTimeout": "30" if ad.endswith("-dlq") or ad == self.s.kuyruk_30 else "60", "MessageRetentionPeriod": "1209600",
             "ReceiveMessageWaitTimeSeconds": "0" if ad.endswith("-dlq") else "20"}
        if not ad.endswith("-dlq"):
            n["RedrivePolicy"] = json.dumps({"deadLetterTargetArn": f"{n['QueueArn']}-dlq", "maxReceiveCount": 3})
        istenen = secenek(args, "--attribute-names", True)
        return {"Attributes": n if not istenen or "All" in istenen else {a: n[a] for a in istenen if a in n}}

    def a_cloudwatch_describe_alarms(self, _):
        return {"MetricAlarms": [{"AlarmName": f"jobify-q-{q}-dlq-not-empty", "AlarmArn": f"arn:aws:cloudwatch:{BOLGE}:{HESAP}:alarm:jobify-q-{q}-dlq-not-empty",
                                  "ActionsEnabled": True, "AlarmActions": [], "StateValue": "OK", "MetricName": "ApproximateNumberOfMessagesVisible", "Namespace": "AWS/SQS",
                                  "Statistic": "Maximum", "Dimensions": [{"Name": "QueueName", "Value": f"jobify-q-{q}-dlq"}], "Period": 300, "EvaluationPeriods": 1,
                                  "Threshold": 0.0, "ComparisonOperator": "GreaterThanThreshold", "TreatMissingData": "notBreaching"}
                                 for q in ("applications", "emails", "matching")], "CompositeAlarms": []}

    # DynamoDB
    TABLOLAR = {"jobify-applications": (("listingId", "email"), 412), "jobify-companies": (("companyId",), 9), "jobify-listings": (("listingId",), 37),
                "jobify-recommendations": (("userId", "listingId"), 268), "jobify-saved": (("userId", "listingId"), 54), "jobify-users": (("userId",), 121)}

    def a_dynamodb_list_tables(self, _):
        return {"TableNames": list(self.TABLOLAR)}

    def _tablo(self, args, islem):
        ad = secenek(args, "--table-name")
        return (ad, None) if ad in self.TABLOLAR else (ad, aws_hata("ResourceNotFoundException", islem, f"Requested resource not found: Table: {ad} not found"))

    def a_dynamodb_describe_table(self, args):
        ad, hata = self._tablo(args, "describe-table")
        if hata:
            return hata
        anahtar, n = self.TABLOLAR[ad]
        return {"Table": {"AttributeDefinitions": [{"AttributeName": a, "AttributeType": "S"} for a in sorted(anahtar)], "TableName": ad,
                          "KeySchema": [{"AttributeName": a, "KeyType": t} for a, t in zip(anahtar, ("HASH", "RANGE"))], "TableStatus": "ACTIVE",
                          "CreationDateTime": "2026-12-14T07:28:27.259000+03:00", "TableSizeBytes": n * 743, "ItemCount": n,
                          "TableArn": f"arn:aws:dynamodb:{BOLGE}:{HESAP}:table/{ad}", "BillingModeSummary": {"BillingMode": "PAY_PER_REQUEST"},
                          "DeletionProtectionEnabled": False}}

    def a_dynamodb_describe_continuous_backups(self, args):
        _, hata = self._tablo(args, "describe-continuous-backups")
        return hata or {"ContinuousBackupsDescription": {"ContinuousBackupsStatus": "ENABLED", "PointInTimeRecoveryDescription": {"PointInTimeRecoveryStatus": "DISABLED"}}}

    def a_dynamodb_list_backups(self, _):
        return {"BackupSummaries": []}

    def a_dynamodb_scan(self, args):
        ad, hata = self._tablo(args, "scan")
        if hata or secenek(args, "--select") == "COUNT":
            return hata or {"Count": self.TABLOLAR[ad][1], "ScannedCount": self.TABLOLAR[ad][1], "ConsumedCapacity": None}
        return aws_hata("AccessDeniedException", "scan", f"User: arn:aws:iam::{HESAP}:user/dev is not authorized to perform: dynamodb:Scan on resource: "
                        f"arn:aws:dynamodb:{BOLGE}:{HESAP}:table/{ad} because no identity-based policy allows the dynamodb:Scan action")
