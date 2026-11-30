"""Génération du site : pages, échappement, data.json, boucle et bascule."""

import json
import os
import re
from datetime import datetime, timedelta, timezone

from scope_gen import cli
from scope_gen.locale import collecter
from scope_gen.render import calculer_empreinte, write_site
from tests.fixtures.racine import construire, depot, rapport

T = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


def site(tmp_path):
    racine = construire(tmp_path / "racine", T)
    out = tmp_path / "site"
    projets = collecter(racine)
    write_site(out, projets, T, intervalle=3)
    return out, projets


def _tuiles(html):
    """(état, slug) de chaque tuile, dans l'ordre."""
    nav = html[html.index('<nav class="tuiles"') : html.index("</nav>")]
    return re.findall(r'<a class="tuile (\w+)" href="[^"]*?([\w-]+)/"', nav)


def _tuile(html, slug):
    nav = html[html.index('<nav class="tuiles"') : html.index("</nav>")]
    debut = nav.index(f'{slug}/"')
    return nav[debut : nav.index("</a>", debut)]


def _bloc(html, ident, fin="</section>"):
    debut = html.index(f'id="{ident}"')
    return html[debut : html.index(fin, debut)]


def test_accueil(tmp_path):
    out, projets = site(tmp_path)
    home = (out / "index.html").read_text()
    n = sum(len(p.attente) for p in projets)
    assert f'id="attente-total">{n} actions en attente</p>' in home
    # Une tuile par projet, dans l'ordre de _ordre_projets (attente d'abord).
    assert _tuiles(home) == [("attente", "demo"), ("attente", "outils")]
    assert '<a class="tuile attente" href="./demo/" aria-current="true">' in home
    # D8 : sur l'accueil, le volet est celui du 1er projet.
    assert 'class="wide vue-accueil"' in home and 'data-projet="demo"' in home
    assert "quel Client ID Google dois-je utiliser ?" in home
    assert "<title>SCOPE</title>" in home and '<meta name="scope-intervalle" content="3">' in home
    assert '<select name="depot">' not in home and 'id="sidebar"' not in home and "<form" not in home


def test_tuiles_etats_et_stats(tmp_path):
    racine = construire(tmp_path / "r", T)
    rapport(depot(racine, "calme/app", projet="calme"), T - timedelta(days=1), "x", "---\nstatut: termine\n---\n## Résumé\nFini\n")
    rapport(depot(racine, "actif/app", projet="actif"), T - timedelta(minutes=3), "y", "---\nstatut: en-cours\n---\n## Résumé\nEn route\n")
    write_site(tmp_path / "s", collecter(racine), T)
    home = (tmp_path / "s" / "index.html").read_text()
    assert _tuiles(home) == [("attente", "demo"), ("attente", "outils"), ("actif", "actif"), ("calme", "calme")]
    demo = _tuile(home, "demo")
    assert '<span class="pill warn dot" title="1 action en attente">1</span>' in demo
    assert "<b>2</b> en cours" in demo and "2 illisibles" in demo and "muet depuis 3 h" in demo
    assert " PR</span>" not in demo  # pas de token
    assert '<span class="pill info dot" title="1 en cours">1</span>' in _tuile(home, "actif")
    calme = _tuile(home, "calme")
    assert '<span class="pill">calme</span>' in calme and '<time class="court"' in calme


def test_en_attente_texte():
    from scope_gen.render import en_attente_texte

    assert [en_attente_texte(n) for n in (0, 1, 3)] == [
        "Aucune action en attente", "1 action en attente", "3 actions en attente"]


def test_accueil_sans_attente(tmp_path):
    racine = tmp_path / "r"
    d = depot(racine, "p/app", projet="p")
    rapport(d, T, "x", "---\nstatut: termine\n---\n## Résumé\nFini\n")
    write_site(tmp_path / "s", collecter(racine), T)
    home = (tmp_path / "s" / "index.html").read_text()
    assert 'class="resume-attente calme" id="attente-total">Aucune action en attente</p>' in home
    assert _tuiles(home) == [("calme", "p")]
    page = (tmp_path / "s" / "p" / "index.html").read_text()
    assert 'id="attente"' not in page and 'id="recentes"' in page  # pas de bloc d'attente vide


def test_page_projet(tmp_path):
    out, _ = site(tmp_path)
    page = (out / "demo" / "index.html").read_text()
    # Même mise en page que l'accueil, tuile demo sélectionnée.
    assert 'class="wide vue-projet"' in page and "<title>demo — SCOPE</title>" in page
    assert '<a class="tuile attente" href="../demo/" aria-current="page">' in page
    assert 'href="../outils/">' in page and 'aria-current="page"' not in _tuile(page, "outils")
    assert '<a class="retour" href="../">← Projets</a>' in page
    assert '<h1 id="volet-titre">demo</h1>' in page
    # Filtres en boutons, plus de <select> ni de panneau.
    assert '<select name="depot">' not in page and 'id="sidebar"' not in page
    assert 'data-filtre-depot="demo-api"' in page and 'data-filtre-depot="demo-front"' in page
    assert 'data-filtre-statut="en-cours" aria-pressed="false">En cours <span class="n">2</span>' in page
    assert 'data-filtre-statut="illisible"' in page and 'id="count" aria-live="polite">10 demande(s)' in page
    # La question dans une grande carte.
    attente = _bloc(page, "attente")
    assert 'Vous êtes attendu <span class="n">1</span>' in attente and '<article class="card demande"' in attente
    assert "quel Client ID Google dois-je utiliser ?" in attente and "Il faut un token." not in attente
    # En cours : 2 lignes, la 1re ouverte (D4), la silencieuse signalée.
    en_cours = _bloc(page, "en-cours")
    lignes = re.findall(r'<details class="row demande[^"]*"[^>]*>', en_cours)
    assert len(lignes) == 2 and lignes[0].endswith(" open>") and not lignes[1].endswith(" open>")
    assert "muet 3 h" in en_cours and "Sans nouvelles" in en_cours
    # 7 derniers jours en lignes repliées, actions PR et déploiement sur la ligne.
    recentes = _bloc(page, "recentes")
    assert recentes.count('<details class="row demande"') == 4 and " open>" not in recentes
    assert 'class="action a-deploy">déploiement</span>' in recentes and "PR #42" in recentes
    anciennes = _bloc(page, "anciennes", "\n</details>")
    assert "Plus anciennes (1)" in anciennes and "Initialisation du front." in anciennes
    assert page.count("Initialisation du front.") == 2  # résumé de la ligne et corps, rien ailleurs
    assert "Initialisation du front." not in page[: page.index('id="anciennes"')]
    # Illisibles : un seul encart replié.
    illis = _bloc(page, "illisibles", "</details>")
    assert '<details class="bloc illis"' in page and "2 rapports illisibles" in illis and "YAML invalide" in illis
    assert 'data-ouvrir="illisibles"' in page
    # Sans token : invitation, pas de carte de dépôt.
    assert 'class="invitation"' in page and "SCOPE_GH_TOKEN" in page and "repo-card" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page and "<script>alert" not in page
    assert "demo/demo-front/.scope/rapports/" in page


def test_data_json(tmp_path):
    out, projets = site(tmp_path)
    data = json.loads((out / "data.json").read_text())
    assert data["empreinte"] == calculer_empreinte(projets, T)
    demo = next(p for p in data["projets"] if p["slug"] == "demo")
    assert {x["statut"] for x in demo["demandes"]} == {"attente", "en-cours", "termine", "echec", "illisible"}
    etat = json.loads((out / "etat.json").read_text())
    assert etat["empreinte"] == data["empreinte"] and etat["intervalle"] == 3


def test_sans_projet(tmp_path):
    write_site(tmp_path / "s", [], T)
    assert "./scope.sh init" in (tmp_path / "s" / "index.html").read_text()


def test_empreinte_stable_puis_change(tmp_path):
    racine = construire(tmp_path / "r", T)
    a = calculer_empreinte(collecter(racine), T)
    assert a == calculer_empreinte(collecter(racine), T)
    f = next((racine / "demo" / "demo-api" / ".scope" / "rapports").glob("*rate-limit.md"))
    f.write_text(f.read_text().replace("status: in-progress", "status: done"))
    assert calculer_empreinte(collecter(racine), T) != a


def test_boucle_bascule_seulement_si_changement(tmp_path):
    racine = tmp_path / "r"
    d = depot(racine, "p/app", projet="p")
    sitedir = tmp_path / "site"
    sitedir.mkdir()
    assert cli.cycle(sitedir, cli.Config(racine), 3) is True
    premier = os.readlink(sitedir / "current")
    assert (sitedir / "current" / "index.html").exists()
    assert cli.cycle(sitedir, cli.Config(racine), 3) is False  # rien n'a changé
    assert os.readlink(sitedir / "current") == premier
    rapport(d, T, "x", "---\nstatut: en-cours\n---\n## Résumé\nNouveau\n")
    assert cli.cycle(sitedir, cli.Config(racine), 3) is True
    assert os.readlink(sitedir / "current") != premier
    assert sorted(p.name for p in sitedir.glob("build-*")) == sorted([premier, os.readlink(sitedir / "current")])
    rapport(d, T, "y", "---\nstatut: termine\n---\n## Résumé\nEncore\n")
    cli.cycle(sitedir, cli.Config(racine), 3)
    assert premier not in [p.name for p in sitedir.glob("build-*")]  # seuls les deux derniers restent
    assert "Nouveau" in (sitedir / "current" / "p" / "index.html").read_text()


def test_boucle_survit_a_une_erreur(tmp_path, monkeypatch):
    appels = []

    def casse(*a):
        appels.append(1)
        raise RuntimeError("boum")

    monkeypatch.setattr(cli, "cycle", casse)
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    cli.boucle(tmp_path / "s", cli.Config(tmp_path), 0.01, tours=2)
    assert len(appels) == 2


def test_cli_une_fois(tmp_path, capsys):
    racine = construire(tmp_path / "r", T)
    assert cli.main(["--racine", str(racine), "--out", str(tmp_path / "o"), "--projets", str(tmp_path / "aucun")]) == 0
    assert "2 projet(s)" in capsys.readouterr().out
    assert '<meta name="scope-intervalle" content="0">' in (tmp_path / "o" / "index.html").read_text()


def test_empreinte_change_avec_le_code(tmp_path, monkeypatch):
    from scope_gen import render

    projets = collecter(construire(tmp_path / "r", T))
    a = calculer_empreinte(projets, T)
    monkeypatch.setattr(render, "CODE", "autre-version-du-code")
    assert calculer_empreinte(projets, T) != a
