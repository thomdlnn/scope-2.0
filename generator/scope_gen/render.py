"""Génération du site statique : index.html, <projet>/index.html, data.json, etat.json.

L'accueil et les pages projet partagent la même mise en page : une colonne de
tuiles (un projet par tuile) et le projet sélectionné dans un volet."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from html import escape
from importlib import resources
from pathlib import Path
from string import Template
from typing import Any

from . import __version__
from .demandes import ATTENTE, ECHEC, EN_COURS, ILLISIBLE, TERMINE, Demande
from .locale import Projet, silencieuse
from .models import RepoStatus
from .markdown_safe import render_markdown

def _empreinte_code() -> str:
    """Empreinte du code du générateur (Python, gabarits, CSS, JS) : une mise à jour
    de SCOPE régénère le site même si aucun rapport n'a changé."""
    racine = Path(__file__).parent
    h = hashlib.sha256()
    for f in sorted(racine.rglob("*")):
        if f.is_file() and f.suffix in {".py", ".html", ".css", ".js"}:
            h.update(f.relative_to(racine).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


CODE = _empreinte_code()

STATUT_LABELS = {
    EN_COURS: "En cours",
    ATTENTE: "Attend votre réponse",
    TERMINE: "Terminé",
    ECHEC: "Échec",
    ILLISIBLE: "Illisible",
}
ACTION_LABELS = {
    "code": "code",
    "commit": "commit",
    "push": "push",
    "pr": "PR",
    "deploy": "déploiement",
    "hors-depot": "hors dépôt",
}


def e(value: Any) -> str:
    return escape("" if value is None else str(value), quote=True)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def fmt_dt(dt: datetime | None) -> str:
    if not dt:
        return '<span class="muted">date inconnue</span>'
    txt = dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f'<time datetime="{e(iso(dt))}">{e(txt)}</time>'


def render_inline(text: str | None) -> str:
    """Markdown d'une ligne (code, gras, liens), sans paragraphe englobant."""
    html = render_markdown(text)
    if html.startswith("<p>") and html.endswith("</p>") and html.count("<p>") == 1:
        html = html[3:-4]
    return html


def badge(statut: str) -> str:
    return f'<span class="badge s-{e(statut)}">{e(STATUT_LABELS.get(statut, statut))}</span>'


def _tpl(name: str) -> Template:
    return Template(resources.files("scope_gen.templates").joinpath(name).read_text(encoding="utf-8"))


def page(title: str, body: str, root: str, generated: datetime, empreinte: str, intervalle: float, main_class: str = "") -> str:
    return _tpl("layout.html").substitute(
        main_class=main_class,
        title=e(title),
        body=body,
        root=root,
        generated=fmt_dt(generated),
        version=e(__version__),
        empreinte=e(empreinte),
        code=e(CODE),
        intervalle=e(f"{intervalle:g}"),
    )


# --- Une demande -------------------------------------------------------------------
def _points_html(d: Demande) -> str:
    if not d.points:
        return ""
    lis = []
    for p in d.points:
        # Une attente de l'ancien format levée n'est plus une question ouverte.
        nature = "remarque" if d.attente_levee else p.nature
        label = "Question" if nature == "question" else "Remarque"
        lis.append(f'<li class="pt pt-{e(nature)}"><span class="k">{label}</span><div class="md">{render_markdown(p.texte)}</div></li>')
    return f'<ul class="pour-vous" aria-label="Pour vous">{"".join(lis)}</ul>'


def _fichier(d: Demande) -> str:
    return f"{d.depot_chemin}/.scope/rapports/{d.fichier}"


def _actions_html(d: Demande, seulement: tuple[str, ...] | None = None) -> str:
    actions = list(d.actions)
    if d.pr and "pr" not in actions:
        actions.append("pr")
    return "".join(
        f'<span class="action a-{e(a)}">{e(f"PR #{d.pr}" if a == "pr" and d.pr else ACTION_LABELS[a])}</span>'
        for a in actions
        if seulement is None or a in seulement
    )


def _avertissements_html(d: Demande) -> str:
    if not d.avertissements:
        return ""
    return '<p class="warning">' + " · ".join(e(a) for a in d.avertissements) + "</p>"


def _fichier_html(d: Demande) -> str:
    debut = f"Commencée {fmt_dt(d.debut)} · " if d.debut and d.debut != d.maj else ""
    return f'<p class="fichier muted">{debut}<code>{e(_fichier(d))}</code></p>'


def _demande_html(d: Demande, maintenant: datetime) -> str:
    """Grande carte : réservée aux demandes qui attendent une réponse."""
    attrs = f'id="{e(d.ident)}" data-depot="{e(d.depot)}" data-statut="{e(d.etat)}"'
    actions = _actions_html(d)
    silence = (
        f'<p class="silence">Sans nouvelles depuis {fmt_dt(d.date)}</p>' if silencieuse(d, maintenant) else ""
    )
    branche = f'<span class="branche"><code>{e(d.branche)}</code></span>' if d.branche else ""
    agent = f'<span class="agent">{e(d.agent)}</span>' if d.agent else ""
    demande = f'<p class="requete">« {e(d.demande)} »</p>' if d.demande else ""
    detail_md = f'<div class="md">{render_markdown(d.detail_md)}</div>' if d.detail_md else ""
    return f"""<article class="card demande" {attrs}>
  <header class="meta">{fmt_dt(d.date)} <span class="depot">{e(d.depot)}</span> {branche} {agent} {badge(d.etat)}</header>
  {demande}
  <p class="summary">{render_inline(d.resume)}</p>
  {f'<p class="actions" aria-label="Actions">{actions}</p>' if actions else ''}
  {silence}
  {_points_html(d)}
  {_avertissements_html(d)}
  <details id="{e(d.ident)}-detail"><summary>Détail</summary>{detail_md}
    {_fichier_html(d)}</details>
</article>"""


def _date_courte(dt: datetime | None) -> str:
    """Heure si aujourd'hui, date courte sinon (mise en forme par app.js)."""
    if not dt:
        return '<span class="muted">—</span>'
    txt = dt.astimezone(timezone.utc).strftime("%d/%m %H:%M")
    return f'<time class="court" datetime="{e(iso(dt))}">{e(txt)}</time>'


def _duree(depuis: datetime, maintenant: datetime) -> str:
    minutes = max(0, int((maintenant - depuis).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60} h"
    return f"{minutes // (24 * 60)} j"


def _muet_html(d: Demande, maintenant: datetime, prefixe: str = "muet") -> str:
    """« muet 3 h » : recalculé côté navigateur à partir de data-depuis."""
    return (
        f'<span class="muet" data-depuis="{e(iso(d.date))}" data-prefixe="{e(prefixe)}" '
        f'title="Sans nouvelles depuis {e(d.date.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))}">'
        f"{e(prefixe)} {e(_duree(d.date, maintenant))}</span>"
    )


def _ligne_html(d: Demande, maintenant: datetime, ouverte: bool = False) -> str:
    """Ligne compacte dépliable : en cours, 7 derniers jours, plus anciennes."""
    muet = silencieuse(d, maintenant)
    cls = "row demande silence" if muet else "row demande"
    date = _muet_html(d, maintenant) if muet else _date_courte(d.date)
    etat = '<span class="badge s-attente">Sans nouvelles</span>' if muet else badge(d.etat)
    if d.demande:
        texte = f"{e(d.demande)}<em> · {render_inline(d.resume)}</em>"
    else:
        texte = render_inline(d.resume)
    infos = [f"<code>{e(d.branche)}</code>" if d.branche else "", e(d.agent) if d.agent else ""]
    infos.append(f"mis à jour {fmt_dt(d.date)}")
    silence = f'<p class="silence">Sans nouvelles depuis {fmt_dt(d.date)}</p>' if muet else ""
    toutes = _actions_html(d)
    detail_md = f'<div class="md">{render_markdown(d.detail_md)}</div>' if d.detail_md else ""
    return f"""<details class="{cls}" id="{e(d.ident)}" data-depot="{e(d.depot)}" data-statut="{e(d.etat)}"{" open" if ouverte else ""}>
  <summary><span class="r-date">{date}</span><span class="r-depot">{e(d.depot)}</span><span class="r-texte">{texte}</span><span class="r-etat">{_actions_html(d, ("pr", "deploy"))}{etat}</span></summary>
  <div class="corps">
    <p class="meta">{" · ".join(x for x in infos if x)}</p>
    {f'<p class="requete">« {e(d.demande)} »</p>' if d.demande else ""}
    <p class="summary">{render_inline(d.resume)}</p>
    {f'<p class="actions" aria-label="Actions">{toutes}</p>' if toutes else ""}
    {silence}
    {_points_html(d)}
    {_avertissements_html(d)}
    {detail_md}
    {_fichier_html(d)}
  </div>
</details>"""


def _lignes(demandes: list[Demande], maintenant: datetime, premiere_ouverte: bool = False) -> str:
    return "\n".join(_ligne_html(d, maintenant, premiere_ouverte and i == 0) for i, d in enumerate(demandes))


def _trier(demandes: list[Demande]) -> list[Demande]:
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(demandes, key=lambda d: (d.date or epoch, d.fichier), reverse=True)


def en_attente_texte(n: int) -> str:
    """« Aucune action en attente », « 1 action en attente », « 3 actions en attente »."""
    if not n:
        return "Aucune action en attente"
    return f"{n} action{'s' if n > 1 else ''} en attente"


def _ordre_projets(projets: list[Projet]) -> list[Projet]:
    """Projets qui attendent quelque chose d'abord, puis en cours, puis par activité récente."""
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(projets, key=lambda p: (not p.attente, not p.en_cours, -(p.derniere or epoch).timestamp(), p.slug))


# --- Tuiles ---------------------------------------------------------------------------
def _etat_projet(p: Projet) -> str:
    return "attente" if p.attente else "actif" if p.en_cours else "calme"


def _pastille_projet(p: Projet, long: bool = False) -> str:
    if p.attente:
        n = len(p.attente)
        txt = en_attente_texte(n) if long else str(n)
        return f'<span class="pill warn dot" title="{e(en_attente_texte(n))}">{e(txt)}</span>'
    if p.en_cours:
        n = len(p.en_cours)
        return f'<span class="pill info dot" title="{n} en cours">{e(f"{n} en cours" if long else n)}</span>'
    return '<span class="pill">calme</span>'


def _tuile_html(p: Projet, root: str, maintenant: datetime, courant: str | None) -> str:
    stats = []
    if p.en_cours:
        stats.append(f"<span><b>{len(p.en_cours)}</b> en cours</span>")
    if p.etats is not None and p.prs_ouvertes:
        stats.append(f"<span><b>{p.prs_ouvertes}</b> PR</span>")
    if p.illisibles:
        n = len(p.illisibles)
        stats.append(f'<span class="pill bad">{n} illisible{"s" if n > 1 else ""}</span>')
    muettes = [d for d in p.en_cours if silencieuse(d, maintenant)]
    if muettes:
        recente = max(muettes, key=lambda d: d.date)
        stats.append(_muet_html(recente, maintenant, "muet depuis"))
    if not stats and p.derniere:
        stats.append(f"<span>actif {_date_courte(p.derniere)}</span>")
    courant_attr = f' aria-current="{courant}"' if courant else ""
    return f"""<a class="tuile {_etat_projet(p)}" href="{root}/{e(p.slug)}/"{courant_attr}>
  <div class="t-head"><span class="t-nom">{e(p.titre)}</span>{_pastille_projet(p)}</div>
  {f'<div class="t-stats">{"".join(stats)}</div>' if stats else ""}
</a>"""


# --- Dépôts GitHub (avec token) -----------------------------------------------------
def _ext(url: str | None, label_html: str, cls: str = "") -> str:
    if not url:
        return label_html
    c = f' class="{cls}"' if cls else ""
    return f'<a href="{e(url)}"{c} rel="noopener noreferrer" target="_blank">{label_html}</a>'


def _filtre_depot(nom: str, titre: str = "Afficher les demandes de ce clone") -> str:
    return (
        f'<button type="button" class="chip" data-filtre-depot="{e(nom)}" aria-pressed="false" '
        f'title="{e(titre)}">{e(nom)}</button>'
    )


def _repo_html(repo: str, st: RepoStatus | None, clones: list[str]) -> str:
    nom = repo.rsplit("/", 1)[-1]
    url = f"https://github.com/{repo}"
    lignes = []
    pills = []
    prs = ""
    if st is None:
        lignes.append('<p class="muted">lecture en cours…</p>')
    elif st.error:
        lignes.append(f'<p class="error">{e(st.error)}</p>')
    else:
        c = st.last_commit
        if c:
            branche = f" <code>{e(st.default_branch)}</code>" if st.default_branch else ""
            lignes.append(
                f'<p class="repo-l commit">{_ext(c.url, f"<code>{e(c.short)}</code>")}{branche}'
                f' {fmt_dt(c.date) if c.date else ""} <span class="commit-msg">{e(c.message or "")}</span></p>'
            )
        d = st.deploy
        if d:
            titre = f"Déployé ({d.environnement})"
            if d.error:
                pills.append(f'<span class="badge" title="{e(titre)} : {e(d.error)}">version illisible</span>')
            else:
                if d.en_attente == 0:
                    etat = '<span class="badge s-termine">à jour</span>'
                elif d.en_attente:
                    etat = f'<span class="badge s-attente">{d.en_attente} commit(s) à déployer</span>'
                else:
                    etat = '<span class="badge">écart inconnu</span>'
                pills.append(
                    f'<span class="deploy" title="{e(titre)}">{_ext(d.source_url, f"<code>{e(d.short)}</code>")} {etat}</span>'
                )
        if st.prs is not None:
            n = f"{len(st.prs)}+" if st.prs_capped else str(len(st.prs))
            if st.prs:
                pills.append(f'<span class="badge s-en-cours">{e(n)} PR</span>')
                items = "".join(
                    f'<li>{_ext(pr.url, f"#{pr.number} {e(pr.title)}")}'
                    f'{" <span class=badge>brouillon</span>" if pr.brouillon else ""}'
                    f'{f" <span class=muted>· {e(pr.auteur)}</span>" if pr.auteur else ""}</li>'
                    for pr in st.prs
                )
                prs = (
                    f'<details class="prs-liste" id="prs-{e(repo.replace("/", "-"))}"><summary>{e(n)} PR ouverte(s)</summary>'
                    f'<ul class="prs">{items}</ul><p>{_ext(url + "/pulls", "Toutes les PR sur GitHub")}</p></details>'
                )
        if st.prs is None or st.warning:
            pills.append(f'<span class="badge" title="{e(st.warning or "")}">PR non lues</span>')
    last_sha = st.last_commit.sha if st and st.last_commit else ""
    deploy_sha = st.deploy.version if st and st.deploy and st.deploy.version else ""
    pills_html = f'<p class="repo-l">{" ".join(pills)}</p>' if pills else ""
    return f"""<li class="repo-card" data-repo-name="{e(nom)}" data-last-sha="{e(last_sha)}" data-deploy-sha="{e(deploy_sha)}">
      <div class="repo-head">{_ext(url, f"<strong>{e(nom)}</strong> <small>{e(repo)}</small>", "repo-link")}</div>
      {"".join(lignes)}
      {pills_html}
      <p class="repo-l live" hidden><span class="k">En production</span> <span class="val"></span></p>
      {prs}
      <p class="chips">{" ".join(_filtre_depot(c) for c in clones)}</p>
    </li>"""


LIEN_TOKEN = "https://github.com/thomdlnn/scope-2.0/blob/main/README.fr.md#optionnel--un-token-github"


def _depots_html(p: Projet) -> str:
    if not p.depots:
        return ""
    if p.etats is None:
        puces = " ".join(_filtre_depot(x.nom, x.relatif) for x in p.depots)
        return f"""<section class="depots" aria-labelledby="depots-titre">
  <h2 class="sous-titre" id="depots-titre">Dépôts · clic pour filtrer</h2>
  <p class="chips">{puces}</p>
  <p class="invitation">Ajoutez un token GitHub en lecture seule (<code>SCOPE_GH_TOKEN</code> dans <code>.env</code>) pour voir ici les PR ouvertes, les derniers commits et les déploiements. {_ext(LIEN_TOKEN, "Comment faire")}</p>
</section>"""
    clones: dict[str, list[str]] = {}
    for d in p.depots:
        if d.github:
            clones.setdefault(d.github, []).append(d.nom)
    cartes = "".join(_repo_html(r, st, clones.get(r, [])) for r, st in p.etats)
    hors = "".join(
        f'<li class="repo-card repo-sans"><div class="repo-head"><strong>{e(d.nom)}</strong></div>'
        f'<p class="muted repo-l">pas de remote origin sur GitHub</p>'
        f'<p class="chips">{_filtre_depot(d.nom, d.relatif)}</p></li>'
        for d in p.sans_github
    )
    return f"""<section class="depots" aria-labelledby="depots-titre">
  <h2 class="sous-titre" id="depots-titre">Dépôts · clic pour filtrer</h2>
  <ul class="repo-grid">{cartes}{hors}</ul>
</section>"""


def _kpis_html(p: Projet) -> str:
    items = []
    if p.etats is not None:
        n = p.prs_ouvertes or 0
        q = "+".join(["is:pr", "is:open"] + [f"repo:{r}" for r in p.repos_github])
        items.append(f'<li class="kpi"><span class="k">PR ouvertes</span>{_ext("https://github.com/pulls?q=" + q, f"<strong>{n}</strong>")}</li>')
        deployed = [st for _r, st in p.etats if st and st.deploy and not st.deploy.error]
        if deployed:
            commits = sum(st.deploy.en_attente or 0 for st in deployed)
            val = (
                f'<span class="badge s-attente">{commits} commit(s)</span>'
                if commits
                else '<span class="badge s-termine">tout est déployé</span>'
            )
            items.append(f'<li class="kpi"><span class="k">À déployer</span>{val}</li>')
        erreurs = sum(1 for _r, st in p.etats if st and st.error)
        if erreurs:
            items.append(f'<li class="kpi"><span class="k">Dépôts en erreur</span><span class="badge s-echec">{erreurs}</span></li>')
    sante = p.reglages.sante if p.reglages else None
    if sante:
        items.append(
            f'<li class="kpi" id="health" data-url="{e(sante)}"><span class="k">Santé</span>'
            f'<a class="badge" href="{e(sante)}" rel="noopener noreferrer" target="_blank">vérification…</a></li>'
        )
    if p.illisibles:
        n = len(p.illisibles)
        items.append(
            f'<li class="kpi alerte-kpi"><a href="#illisibles" data-ouvrir="illisibles">'
            f'{n} rapport{"s" if n > 1 else ""} illisible{"s" if n > 1 else ""}</a></li>'
        )
    return f'<ul class="kpis" aria-label="Résumé du projet">{"".join(items)}</ul>' if items else ""


# --- Volet : vue d'un projet ----------------------------------------------------------
STATUT_FILTRES = (
    (ATTENTE, "En attente"),
    (EN_COURS, "En cours"),
    (TERMINE, "Terminées"),
    (ECHEC, "Échec"),
    (ILLISIBLE, "Illisibles"),
)


def _filtres_html(p: Projet) -> str:
    puces = ['<button type="button" class="chip" data-filtre-statut="" aria-pressed="true">Toutes</button>']
    for statut, label in STATUT_FILTRES:
        n = sum(1 for d in p.demandes if d.etat == statut)
        if n:
            puces.append(
                f'<button type="button" class="chip" data-filtre-statut="{statut}" aria-pressed="false">'
                f'{label} <span class="n">{n}</span></button>'
            )
    return f"""<div class="filtres" id="filtres" role="group" aria-label="Filtrer par statut">
  {"".join(puces)}
  <span class="count" id="count" aria-live="polite">{len(p.demandes)} demande(s)</span>
</div>"""


def _bloc_lignes(ident: str, titre: str, demandes: list[Demande], maintenant: datetime, premiere_ouverte: bool = False, cls: str = "") -> str:
    if not demandes:
        return ""
    return f"""<section class="bloc {cls}" id="{ident}" aria-labelledby="{ident}-titre">
  <h2 id="{ident}-titre">{e(titre)} <span class="n">{len(demandes)}</span></h2>
  <div class="rows">{_lignes(demandes, maintenant, premiere_ouverte)}</div>
</section>"""


def _illisibles_html(p: Projet) -> str:
    if not p.illisibles:
        return ""
    n = len(p.illisibles)
    lignes = "".join(
        f'<li class="demande" id="{e(d.ident)}" data-depot="{e(d.depot)}" data-statut="{ILLISIBLE}">'
        f'<code>{e(_fichier(d))}</code> <span class="error">{e(d.erreur)}</span></li>'
        for d in p.illisibles
    )
    return f"""<details class="bloc illis" id="illisibles">
  <summary>{n} rapport{"s" if n > 1 else ""} illisible{"s" if n > 1 else ""}</summary>
  <ul>{lignes}</ul>
</details>"""


def _volet_html(p: Projet, maintenant: datetime, root: str) -> str:
    attente = _trier(p.attente)
    bloc_attente = (
        f"""<section class="bloc attente" id="attente" aria-labelledby="attente-titre">
  <h2 id="attente-titre">Vous êtes attendu <span class="n">{len(attente)}</span></h2>
  {"".join(_demande_html(d, maintenant) for d in attente)}
</section>"""
        if attente
        else ""
    )
    anciennes = _trier(p.anciennes(maintenant))
    plus = (
        f"""<details class="bloc anciennes" id="anciennes"><summary>Plus anciennes ({len(anciennes)})</summary>
  <div class="rows">{_lignes(anciennes, maintenant)}</div>
</details>"""
        if anciennes
        else ""
    )
    n = len(p.demandes)
    derniere = f" · dernière activité {_date_courte(p.derniere)}" if p.derniere else ""
    vide = '<p class="empty">Aucune demande pour l\'instant.</p>' if not p.demandes else ""
    return f"""<section class="volet" id="volet" aria-labelledby="volet-titre" data-projet="{e(p.slug)}">
  <a class="retour" href="{root}/">← Projets</a>
  <header class="volet-head">
    <h1 id="volet-titre">{e(p.titre)}</h1>{_pastille_projet(p, long=True)}
    <span class="volet-meta">{n} demande{"s" if n > 1 else ""}{derniere}</span>
  </header>
  {_kpis_html(p)}
  {_depots_html(p)}
  {_filtres_html(p) if p.demandes else vide}
  {bloc_attente}
  {_bloc_lignes("en-cours", "En cours", _trier(p.en_cours), maintenant, premiere_ouverte=True, cls="en-cours")}
  {_bloc_lignes("recentes", "7 derniers jours", _trier(p.recentes(maintenant)), maintenant)}
  {plus}
  {_illisibles_html(p)}
  <p class="empty" id="no-match" hidden>Aucune demande ne correspond aux filtres.</p>
</section>"""


# --- Pages : accueil et /<projet>/ (même mise en page) ---------------------------------
def render_vue(
    projets: list[Projet],
    selection: Projet | None,
    generated: datetime,
    empreinte: str,
    intervalle: float,
    alertes: list[str] | None = None,
    root: str = ".",
    accueil: bool = True,
) -> str:
    """Colonne de tuiles à gauche, projet sélectionné dans le volet à droite."""
    alerte = (
        '<div class="card error-box"><strong>Réglages ignorés (projects/*.yml)</strong><ul>'
        + "".join(f"<li>{e(a)}</li>" for a in alertes)
        + "</ul></div>"
        if alertes
        else ""
    )
    if not projets:
        body = f"""{alerte}
<p class="empty">Aucun rapport trouvé. Installez la consigne dans un dépôt avec <code>./scope.sh init &lt;projet&gt; &lt;dossier-du-clone&gt;</code>, puis demandez quelque chose à votre agent.</p>"""
        return page("SCOPE", body, root, generated, empreinte, intervalle, main_class="wide")
    n = sum(len(p.attente) for p in projets)
    courant = "true" if accueil else "page"
    tuiles = "\n".join(
        _tuile_html(p, root, generated, courant if selection is not None and p.slug == selection.slug else None)
        for p in _ordre_projets(projets)
    )
    volet = _volet_html(selection, generated, root) if selection is not None else ""
    body = f"""{alerte}
<div class="vue">
  <aside class="colonne" id="colonne">
    <p class="resume-attente {"attente" if n else "calme"}" id="attente-total">{e(en_attente_texte(n))}</p>
    <nav class="tuiles" aria-label="Projets">
{tuiles}
    </nav>
  </aside>
  {volet}
</div>"""
    titre = "SCOPE" if accueil or selection is None else f"{selection.titre} — SCOPE"
    return page(titre, body, root, generated, empreinte, intervalle, main_class="wide " + ("vue-accueil" if accueil else "vue-projet"))


def render_home(projets: list[Projet], generated: datetime, empreinte: str, intervalle: float, alertes: list[str] | None = None) -> str:
    """Accueil : le volet montre le projet le plus urgent (1er dans l'ordre des tuiles)."""
    ordre = _ordre_projets(projets)
    return render_vue(projets, ordre[0] if ordre else None, generated, empreinte, intervalle, alertes)


def render_project(
    p: Projet,
    generated: datetime,
    empreinte: str,
    intervalle: float,
    projets: list[Projet] | None = None,
    alertes: list[str] | None = None,
) -> str:
    return render_vue(projets or [p], p, generated, empreinte, intervalle, alertes, root="..", accueil=False)


# --- Données et écriture -------------------------------------------------------------
def donnees(projets: list[Projet]) -> list[dict]:
    return [
        {
            "slug": p.slug,
            "titre": p.titre,
            "depots": [{"nom": x.nom, "chemin": x.relatif} for x in p.depots],
            "demandes": [d.to_dict() for d in p.demandes],
            "github": None if p.etats is None else [
                {"repo": r, "etat": st.to_dict() if st else None} for r, st in p.etats
            ],
            "sante": p.reglages.sante if p.reglages else None,
        }
        for p in projets
    ]


def calculer_empreinte(projets: list[Projet], maintenant: datetime, alertes: list[str] | None = None) -> str:
    """Change dès que l'affichage change : contenu des rapports, mais aussi
    demandes qui deviennent silencieuses ou sortent des 7 derniers jours."""
    etat = {
        "v": __version__,
        "code": CODE,
        "p": donnees(projets),
        "alertes": alertes or [],
        "silence": sorted(d.ident for p in projets for d in p.demandes if silencieuse(d, maintenant)),
        "recentes": sorted(d.ident for p in projets for d in p.recentes(maintenant)),
    }
    return hashlib.sha256(json.dumps(etat, sort_keys=True, default=str).encode()).hexdigest()[:16]


def ecrire_etat(out: Path, empreinte: str, verifie: datetime, intervalle: float) -> None:
    """etat.json : petit fichier relu par la page toutes les quelques secondes."""
    tmp = out / ".etat.json.tmp"
    tmp.write_text(
        json.dumps({"empreinte": empreinte, "code": CODE, "verifie_a": iso(verifie), "intervalle": intervalle}), encoding="utf-8"
    )
    tmp.replace(out / "etat.json")


def write_site(
    out: Path,
    projets: list[Projet],
    generated: datetime | None = None,
    empreinte: str | None = None,
    intervalle: float = 0,
    alertes: list[str] | None = None,
) -> str:
    """Écrit le site dans `out` (qui doit être vide ou absent). Renvoie l'empreinte."""
    generated = generated or datetime.now(timezone.utc)
    empreinte = empreinte or calculer_empreinte(projets, generated, alertes)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    static = resources.files("scope_gen.static")
    for name in ("style.css", "app.js"):
        (out / "assets" / name).write_text(static.joinpath(name).read_text(encoding="utf-8"), encoding="utf-8")
    (out / "index.html").write_text(render_home(projets, generated, empreinte, intervalle, alertes), encoding="utf-8")
    for p in projets:
        d = out / p.slug
        d.mkdir(exist_ok=True)
        (d / "index.html").write_text(render_project(p, generated, empreinte, intervalle, projets, alertes), encoding="utf-8")
    data = {"genere_a": iso(generated), "version": __version__, "empreinte": empreinte, "projets": donnees(projets)}
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    ecrire_etat(out, empreinte, generated, intervalle)
    return empreinte
