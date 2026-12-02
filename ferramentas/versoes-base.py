#!/usr/bin/env python3
"""Lista as versões das apps de fora que entram na BASE (02-12-2026).

Uso: versoes-base.py remotas [frappe_docker_sha]   → JSON com o commit de cada ramo do apps.json (git ls-remote)
     versoes-base.py imagem <imagem> <json>        → acrescenta o __version__ de cada app lido da imagem
     versoes-base.py diferencas <antigo> <novo>     → texto em markdown com o que muda (para o pull request)
"""
import json, re, subprocess, sys

NOSSAS = {"orbit", "orbit_tempo"}


def apps():
    out = [{"app": "frappe", "url": "https://github.com/frappe/frappe", "branch": "version-16"}]
    for a in json.load(open("apps.json")):
        nome = a.get("app") or a["url"].rstrip("/").split("/")[-1]
        if nome not in NOSSAS:
            out.append({"app": nome, "url": a["url"], "branch": a["branch"]})
    return out


def remotas(fd_sha=""):
    res = {"frappe_docker": fd_sha, "apps": {}}
    for a in apps():
        linha = subprocess.run(["git", "ls-remote", a["url"], f"refs/heads/{a['branch']}"],
                               capture_output=True, text=True, check=True).stdout.split()
        res["apps"][a["app"]] = {"url": a["url"], "ramo": a["branch"], "commit": linha[0] if linha else ""}
    print(json.dumps(res, indent=2))


def imagem(img, caminho):
    res = json.load(open(caminho))
    for nome in res["apps"]:
        cmd = (f"grep -m1 -E '^__version__' /home/frappe/frappe-bench/apps/{nome}/{nome}/__init__.py "
               f"|| grep -m1 -E '^version' /home/frappe/frappe-bench/apps/{nome}/pyproject.toml || true")
        txt = subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", img, "-c", cmd],
                             capture_output=True, text=True).stdout
        m = re.search(r"""['"]([^'"]+)['"]""", txt)
        res["apps"][nome]["versao"] = m.group(1) if m else ""
    json.dump(res, open(caminho, "w"), indent=2)
    print(open(caminho).read())


def diferencas(antigo, novo):
    try:
        a = json.load(open(antigo))["apps"]
    except Exception:
        a = {}
    n = json.load(open(novo))["apps"]
    linhas = ["| App | Antes | Agora | |", "|---|---|---|---|"]
    for nome, v in n.items():
        ant = a.get(nome, {})
        muda = ant.get("commit") != v.get("commit")
        ligacao = (f"[ver]({v['url']}/compare/{ant['commit'][:12]}...{v['commit'][:12]})"
                   if muda and ant.get("commit") else "")
        linhas.append(f"| {nome} | {ant.get('versao', '—')} `{(ant.get('commit') or '')[:7]}` | "
                      f"{v.get('versao', '—')} `{v['commit'][:7]}` | {'**muda** ' + ligacao if muda else 'igual'} |")
    print("\n".join(linhas))


if __name__ == "__main__":
    c = sys.argv[1]
    if c == "remotas":
        remotas(sys.argv[2] if len(sys.argv) > 2 else "")
    elif c == "imagem":
        imagem(sys.argv[2], sys.argv[3])
    elif c == "diferencas":
        diferencas(sys.argv[2], sys.argv[3])
