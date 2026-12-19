"""Claude Code Bash izin desenlerinin yaklaşık eşleştiricisi.

Gerçek kararı Claude Code verir; bu yalnız belgedeki komutların settings.json ile tutarlılığını sınar.
Bileşik komutlar parçalara ayrılır ve en kısıtlayıcı sonuç alınır. Bir betiğin içi görülmez.
"""
import fnmatch
import json
import re
from pathlib import Path

SIRA = ("deny", "ask", "allow")


def yukle(kok):
    izin = json.loads(Path(kok, ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]
    return {k: [r[5:-1] for r in izin.get(k, []) if r.startswith("Bash(")] for k in SIRA}


def _uyar(komut, desen):
    return fnmatch.fnmatchcase(komut, desen) or (desen.endswith(" *") and komut == desen[:-2])


def karar(komut, kurallar):
    """'deny' | 'ask' | 'allow' | 'yok' (listede yok: izin moduna kalır)."""
    sonuc = []
    for parca in re.split(r"&&|\|\||[;|\n]", komut):
        parca = parca.strip()
        if not parca or re.match(r"cd(\s|$)", parca):
            continue
        sonuc.append(next((k for k in SIRA if any(_uyar(parca, d) for d in kurallar[k])), "yok"))
    return min(sonuc, key=("deny", "ask", "yok", "allow").index, default="yok")
