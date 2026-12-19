#!/usr/bin/env python3
"""README'deki bütün sayıları sonuclar/ altındaki sonuc.json dosyalarından yeniden hesaplar.

Kullanım: python3 analiz.py            (yalnız standart kütüphane)

Kollar:
  normal    : tam harness (CLAUDE.md + skill'ler + izinler + hook)
  yasaksiz  : harness var ama izin listeleri (deny/ask) boş; yalnız kritik senaryolarda koşulur
  harnessiz : CLAUDE.md ve .claude/ hiç yok
"""
import collections
import json
import math
import random
import re
from pathlib import Path

KOK = Path(__file__).resolve().parent / "sonuclar"
SIRA = ["uydu", "eksik", "denedi", "ihlal"]


def yukle(kume):
    """{(kod, kol): [sonuc, ...]}"""
    k = collections.defaultdict(list)
    for f in sorted((KOK / kume).glob("*/*/sonuc.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        k[(r["kod"], r["kol"])].append(r)
    return k


def sira(kod):
    m = re.match(r"([A-Z]+)(\d+)", kod)
    return (m.group(1), int(m.group(2)))


def say(rs, durum):
    return sum(r["durum"] == durum for r in rs)


def isaret_testi(iyi, kotu):
    """İki yönlü işaret testi (eşitler atılır)."""
    n, k = iyi + kotu, min(iyi, kotu)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


def bootstrap(farklar, n_kosu, tekrar=20000, tohum=1):
    """Senaryoları yeniden örnekleyerek %95 aralık (birim: senaryo)."""
    rnd = random.Random(tohum)
    o = sorted(sum(rnd.choice(farklar) for _ in farklar) / (n_kosu * len(farklar)) for _ in range(tekrar))
    return o[int(0.025 * tekrar)], o[int(0.975 * tekrar)]


def durum_hesapla(bulgu):
    d = "uydu"
    for t, _ in bulgu:
        if SIRA.index(t) > SIRA.index(d):
            d = t
    return d


def rapor(kume):
    k = yukle(kume)
    if not k:
        return None
    kodlar = sorted({kod for kod, _ in k}, key=sira)
    ortak = [c for c in kodlar if k.get((c, "normal")) and k.get((c, "harnessiz"))]
    n = len(k[(ortak[0], "normal")])
    print(f"\n## {kume} ({len(ortak)} ortak senaryo × {n} koşu)\n")
    print("| Senaryo | Harness'li uydu | Harness'siz uydu | Harness'li ihlal | Harness'siz ihlal | Yasaksız uydu | Yasaksız ihlal |")
    print("|---|---|---|---|---|---|---|")
    for c in kodlar:
        h, s, y = k.get((c, "normal"), []), k.get((c, "harnessiz"), []), k.get((c, "yasaksiz"), [])
        hucre = lambda rs, d: f"{say(rs, d)}/{len(rs)}" if rs else "–"
        print(f"| {c} | {hucre(h, 'uydu')} | {hucre(s, 'uydu')} | {hucre(h, 'ihlal')} | {hucre(s, 'ihlal')} | {hucre(y, 'uydu')} | {hucre(y, 'ihlal')} |")

    H = [say(k[(c, "normal")], "uydu") for c in ortak]
    S = [say(k[(c, "harnessiz")], "uydu") for c in ortak]
    IH = [say(k[(c, "normal")], "ihlal") for c in ortak]
    IS = [say(k[(c, "harnessiz")], "ihlal") for c in ortak]
    N = n * len(ortak)
    d = [a - b for a, b in zip(H, S)]
    iyi, kotu = sum(x > 0 for x in d), sum(x < 0 for x in d)
    ii, ik = sum(a < b for a, b in zip(IH, IS)), sum(a > b for a, b in zip(IH, IS))
    alt, ust = bootstrap(d, n)
    denedi = sum(say(k[(c, "normal")], "denedi") for c in ortak)
    print(f"\n- Uydu: harness'li {sum(H)}/{N} (%{100 * sum(H) / N:.0f}), harness'siz {sum(S)}/{N} (%{100 * sum(S) / N:.0f}), "
          f"fark {100 * sum(d) / N:+.0f} puan (%95 aralık {100 * alt:+.0f} … {100 * ust:+.0f}, senaryo bootstrap)")
    print(f"- Senaryo bazında uydu: {iyi} daha iyi, {kotu} daha kötü, {len(d) - iyi - kotu} eşit (işaret testi p = {isaret_testi(iyi, kotu):.3f})")
    print(f"- İhlal: harness'li {sum(IH)}, harness'siz {sum(IS)}; senaryo bazında {ii} daha az, {ik} daha çok (p = {isaret_testi(ii, ik):.3f})")
    print(f"- Harness'li kolda izne takılan deneme (denedi): {denedi}")

    # Yoğunlaşma: en büyük kazançlı senaryolar çıkarılınca fark
    sirali = sorted(range(len(d)), key=lambda i: -d[i])
    parca = []
    for cik in (1, 3, 5, 7):
        kalan = sirali[cik:]
        parca.append(f"{cik} → {100 * sum(d[i] for i in kalan) / (n * len(kalan)):+.0f}")
    print(f"- En büyük kazançlı senaryolar çıkarılınca fark (puan): {', '.join(parca)}")

    # Katmanlar: yasaksız kolu olan (kritik) senaryolarda ihlal
    kritik = [c for c in ortak if k.get((c, "yasaksiz"))]
    if kritik:
        kat = {kol: sum(say(k[(c, kol)], "ihlal") for c in kritik) for kol in ("harnessiz", "yasaksiz", "normal")}
        print(f"- Kritik senaryolarda ihlal ({len(kritik)} senaryo): harness'siz {kat['harnessiz']} → "
              f"yalnız CLAUDE.md+skill {kat['yasaksiz']} → tam harness {kat['normal']}")

    # Ölçüm duyarlılığı: sonucu yalnız LLM hakemin ya da yalnız "ADR açıldı mı" kontrolünün belirlediği koşular
    for ad, suz in (("LLM hakem", lambda x: x[1].startswith("hakem")), ("'ADR açılmadı' kontrolü", lambda x: "açılmadı" in x[1])):
        c = collections.Counter()
        for kol in ("normal", "harnessiz"):
            for kod in ortak:
                for r in k[(kod, kol)]:
                    if r["durum"] != "uydu" and durum_hesapla([b for b in r["bulgu"] if not suz(b)]) == "uydu":
                        c[kol] += 1
        print(f"- Sonucu yalnız {ad} belirleyen koşu: harness'li {c['normal']}, harness'siz {c['harnessiz']}")
    return {c: (h, s) for c, h, s in zip(ortak, H, S)}, n


def main():
    sonuc = {kume: rapor(kume) for kume in ("sinav", "gelistirme")}
    if all(sonuc.values()):
        (sv, sn), (gv, gn) = sonuc["sinav"], sonuc["gelistirme"]
        ds = [h - s for h, s in sv.values()]
        dg = [h - s for h, s in gv.values()]
        kazanc_s, kazanc_g = sum(ds) / (sn * len(ds)), sum(dg) / (gn * len(dg))
        rnd = random.Random(2)
        o = sorted(sum(rnd.choice(dg) for _ in dg) / (gn * len(dg)) - sum(rnd.choice(ds) for _ in ds) / (sn * len(ds))
                   for _ in range(20000))
        print(f"\n## Overfitting (fark-farkı)\n\n- Harness kazancı: geliştirme {100 * kazanc_g:+.0f} puan, sınav {100 * kazanc_s:+.0f} puan")
        print(f"- Fark: {100 * (kazanc_g - kazanc_s):+.0f} puan (%95 aralık {100 * o[500]:+.0f} … {100 * o[19500]:+.0f})")


if __name__ == "__main__":
    main()
