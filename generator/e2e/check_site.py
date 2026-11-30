"""Vérification du site SCOPE dans un navigateur headless (Playwright).

Lancé par scripts/verifier-site.sh dans l'image Docker Playwright, pendant que
le générateur tourne en boucle sur une fausse racine :
  python check_site.py <url_de_base> <racine> <dossier_captures>
Vérifie l'accueil (tuiles + volet) et la vue du projet « demo » (ordinateur et
mobile, clair et sombre), puis la mise à jour en direct : un rapport modifié sur
le disque apparaît sans recharger, filtres et lignes ouvertes ou fermées conservés.
"""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE, RACINE, SHOTS = sys.argv[1].rstrip("/"), Path(sys.argv[2]), sys.argv[3]
VIEWPORTS = {
    "desktop": dict(viewport={"width": 1280, "height": 900}),
    "mobile": dict(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True),
}
errors: list[str] = []


def no_horizontal_scroll(page, label):
    w = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert w[0] <= w[1], f"{label} : défilement horizontal ({w[0]}px > {w[1]}px)"


def watch(page, label):
    page.on("pageerror", lambda exc: errors.append(f"{label} : {exc}"))
    page.on("dialog", lambda d: errors.append(f"{label} : dialogue JS inattendu (XSS ?) {d.message}"))
    page.on("console", lambda m: m.type == "error" and errors.append(f"{label} : console : {m.text}"))


with sync_playwright() as p:
    browser = p.chromium.launch()
    for vp_name, vp in VIEWPORTS.items():
        for scheme in ("light", "dark"):
            label = f"{vp_name}-{scheme}"
            ctx = browser.new_context(color_scheme=scheme, locale="fr-FR", timezone_id="Europe/Paris", **vp)
            page = ctx.new_page()
            watch(page, label)

            # Accueil : compte des attentes, tuiles (ordre, état), volet du 1er projet.
            page.goto(f"{BASE}/")
            expect(page.locator("#attente-total")).to_have_text("2 actions en attente")
            tuiles = page.locator("nav.tuiles .tuile")
            expect(tuiles).to_have_count(2)
            expect(tuiles.nth(0).locator(".t-nom")).to_have_text("demo")
            expect(tuiles.nth(1).locator(".t-nom")).to_have_text("outils")
            expect(tuiles.nth(0)).to_have_class("tuile attente")
            expect(tuiles.nth(0)).to_contain_text("2 en cours")
            expect(tuiles.nth(0)).to_contain_text("2 PR")
            expect(tuiles.nth(0)).to_contain_text("2 illisibles")
            expect(page.locator("#age")).to_contain_text("En direct")
            expect(page.locator(".error-box")).to_contain_text("casse.yml")  # réglage invalide signalé
            expect(page.locator(".tagline")).to_contain_text("La supervision de vos agents IA")
            if vp_name == "desktop":
                expect(page.locator("#volet")).to_be_visible()
                expect(page.locator("#volet h1")).to_have_text("demo")
            else:
                expect(page.locator("#volet")).to_be_hidden()  # téléphone : tuiles seules
            no_horizontal_scroll(page, f"{label} accueil")
            page.screenshot(path=f"{SHOTS}/accueil-{label}.png", full_page=True)

            # Vue projet : un clic sur une tuile est un simple lien.
            tuiles.nth(0).click()
            page.wait_for_url(f"{BASE}/demo/")
            if vp_name == "desktop":
                expect(page.locator('.tuile[aria-current="page"] .t-nom')).to_have_text("demo")
                expect(page.locator(".retour")).to_be_hidden()
            else:
                expect(page.locator("nav.tuiles")).to_be_hidden()
                expect(page.locator(".retour")).to_have_text("← Projets")
            volet = page.locator("#volet")
            expect(volet.locator("h1")).to_have_text("demo")
            expect(page.locator("#main .demande")).to_have_count(10)
            expect(page.locator("#count")).to_have_text("10 demande(s)")
            # Grande carte pour la question, lignes pour le reste (1re en cours ouverte).
            expect(page.locator("#attente .pt-question").first).to_contain_text("quel Client ID Google")
            expect(page.locator("#en-cours details.row")).to_have_count(2)
            expect(page.locator("#en-cours details.row").nth(0)).to_have_attribute("open", "")
            expect(page.locator("#en-cours details.row").nth(1)).not_to_have_attribute("open", "")
            expect(page.locator("#en-cours .row.silence .r-date")).to_contain_text("muet 3 h")
            expect(page.locator("#recentes details.row")).to_have_count(4)
            expect(page.locator("#anciennes > summary")).to_have_text("Plus anciennes (1)")
            expect(page.locator("#illisibles > summary")).to_have_text("2 rapports illisibles")
            page.locator('[data-ouvrir="illisibles"]').click()
            expect(page.locator("#illisibles")).to_have_attribute("open", "")
            expect(page.locator("#illisibles")).to_contain_text("YAML invalide")
            # Indicateurs et santé appelée par le navigateur.
            expect(page.locator("#health a")).to_have_text("Dégradé · 1/2 services")
            expect(page.locator(".kpis")).to_contain_text("PR ouvertes")
            # Cartes de dépôts (token).
            depots = page.locator(".depots")
            expect(page.locator(".invitation")).to_have_count(0)
            front = page.locator('.repo-card[data-repo-name="demo-front"]')
            front.locator(".prs-liste > summary").click()
            expect(front.locator(".prs")).to_contain_text("#12 Page de login Google")
            expect(depots).to_contain_text("PR non lues")
            expect(depots).to_contain_text("2 commit(s) à déployer")
            expect(page.locator('.repo-card[data-repo-name="demo-api"] .live')).to_contain_text("= dernier commit")
            # Filtres : carte de dépôt, puis pastille de statut, gardés dans l'URL.
            depots.locator('[data-filtre-depot="demo-front"]').click()
            expect(page.locator("#count")).to_have_text("5 demande(s)")
            expect(depots.locator('[data-filtre-depot="demo-front"]')).to_have_attribute("aria-pressed", "true")
            assert "depot=demo-front" in page.url
            depots.locator('[data-filtre-depot="demo-front"]').click()
            expect(page.locator("#count")).to_have_text("10 demande(s)")
            page.locator('[data-filtre-statut="en-cours"]').click()
            expect(page.locator("#count")).to_have_text("2 demande(s)")
            assert "statut=en-cours" in page.url
            expect(page.locator("#recentes")).to_be_hidden()
            page.locator('[data-filtre-statut=""]').click()
            depots.locator('[data-filtre-depot="demo-api"]').click()
            expect(page.locator("#count")).to_have_text("5 demande(s)")
            assert "depot=demo-api" in page.url
            expect(page.locator("#attente")).to_be_hidden()  # aucune attente côté demo-api
            depots.locator('[data-filtre-depot="demo-api"]').click()
            no_horizontal_scroll(page, f"{label} projet")
            page.screenshot(path=f"{SHOTS}/projet-{label}.png", full_page=True)
            if vp_name == "mobile":
                page.locator(".retour").click()
                page.wait_for_url(f"{BASE}/")
                expect(page.locator("nav.tuiles")).to_be_visible()
            ctx.close()

    # Mise à jour en direct : filtres, lignes ouvertes ou fermées, santé conservés.
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="fr-FR")
    page = ctx.new_page()
    watch(page, "direct")
    page.goto(f"{BASE}/demo/#depot=demo-api")
    expect(page.locator("#count")).to_have_text("5 demande(s)")
    premiere = page.locator("#en-cours details.row").first
    premiere_id = premiere.get_attribute("id")
    expect(premiere).to_have_attribute("open", "")
    premiere.locator("summary").click()  # fermée par l'utilisateur
    expect(page.locator(f"#{premiere_id}")).not_to_have_attribute("open", "")
    recente = page.locator("#recentes details.row", has_text="Corrige le build")
    recente_id = recente.get_attribute("id")
    recente.locator("summary").click()
    expect(page.locator(f"#{recente_id}")).to_have_attribute("open", "")
    expect(page.locator("#health a")).to_have_text("Dégradé · 1/2 services")

    f = next((RACINE / "demo" / "demo-api" / ".scope" / "rapports").glob("*rate-limit.md"))
    f.write_text(
        f.read_text()
        .replace("status: in-progress", "status: waiting")
        .replace("- Note: the limit", "- Question: is 100 per minute OK?\n- Note: the limit"),
        encoding="utf-8",
    )
    expect(page.locator("#attente .demande", has_text="Add rate limiting")).to_be_visible(timeout=15000)
    expect(page.locator("#attente .pt-question", has_text="is 100 per minute OK?")).to_be_visible()
    expect(page.locator("#attente .demande", has_text="Client ID")).to_be_hidden()  # filtre demo-api
    expect(page.locator('[data-filtre-depot="demo-api"]').first).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#count")).to_have_text("5 demande(s)")
    expect(page.locator(f"#{recente_id}")).to_have_attribute("open", "")  # restée ouverte
    # La migration est maintenant la 1re ligne en cours, ouverte par le serveur.
    expect(page.locator("#en-cours details.row")).to_have_count(1)
    expect(page.locator("#health a")).to_have_text("Dégradé · 1/2 services")  # santé réappliquée
    page.screenshot(path=f"{SHOTS}/direct.png", full_page=True)

    # Une ligne fermée par l'utilisateur ne se rouvre pas à la mise à jour suivante.
    migration = page.locator("#en-cours details.row").first
    migration_id = migration.get_attribute("id")
    if migration.get_attribute("open") is not None:
        migration.locator("summary").click()
    expect(page.locator(f"#{migration_id}")).not_to_have_attribute("open", "")
    f.write_text(f.read_text().replace("Middleware written", "Middleware rewritten"), encoding="utf-8")
    expect(page.locator("#attente .demande", has_text="Middleware rewritten")).to_be_visible(timeout=15000)
    expect(page.locator(f"#{migration_id}")).not_to_have_attribute("open", "")
    browser.close()

if errors:
    print("\n".join(errors))
    sys.exit(1)
print("vérification navigateur : OK")
