"use strict";
// Observatoire FlavorTrends : site statique, lit les JSON de data/ (produits par `flavortrends observatoire`).

const state = { meta: null, geo: "WORLD", segment: "", cards: [], current: null, radar: [], tableView: false, aromes: null };
const $ = (sel) => document.querySelector(sel);
const MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const NBSP = " ";

function el(tag, attrs = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) n.append(c.nodeType ? c : String(c));
  return n;
}
function pct(x) {
  if (x === null || x === undefined) return "n.d.";
  const v = Math.round(x * 100);                 // arrondi d'abord : pas de « −0 % »
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}${NBSP}%`;
}
const share = (x) => (x === null || x === undefined) ? "n.d." : `${Math.round(x * 100)}${NBSP}%`;
const geoLabel = (code) => (state.meta.pays.find((p) => p.code === code) || {}).label || code;
function monthLabel(ym, i) {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(y, m - 1 + i, 1);
  return { short: `${MONTHS[d.getMonth()]} ${d.getFullYear()}`, month: d.getMonth(), year: d.getFullYear() };
}
async function getJSON(path) {
  const r = await fetch(path, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${path} : HTTP ${r.status}`);
  return r.json();
}

// ------------------------------------------------------------------ fiabilité (bandeau)
function renderKpis() {
  const f = state.meta.fiabilite;
  const c3 = (f.prevision.confiance_direction || {})["3 mois"] || [];
  const tres = c3.find((x) => x.niveau === "très sûre"), sure = c3.find((x) => x.niveau === "sûre");
  const gain = (f.prevision.gain_vs_comme_l_an_dernier || {})["3 mois"];
  const cov = (f.prevision.couverture_fourchette_80 || {})["3 mois"];
  const v6 = (f.durabilite_v4 || {})["6"] || {};
  const items = [
    tres && [share(tres.justesse_test_2019_2025), "des directions « très sûres » à 3 mois étaient justes"],
    sure && [share(sure.justesse_test_2019_2025), "des directions « sûres » à 3 mois étaient justes"],
    gain !== undefined && [`−${Math.round(gain * 100)}${NBSP}%`, "d'erreur à 3 mois par rapport à « comme l'an dernier »"],
    v6.durable && [share(v6.durable.justes),
      `des hausses jugées « durables » 6 mois après l'alerte l'étaient vraiment (${share(v6.taux_durables_reference)} au hasard)`],
    cov !== undefined && [share(cov), "des cas tombés dans la fourchette à 80 % (3 mois)"],
  ].filter(Boolean);
  $("#kpis").replaceChildren(...items.map(([v, l]) => el("div", { class: "kpi" }, el("div", { class: "v" }, v),
                                                         el("div", { class: "l" }, l))));
  renderVerif(f.verification_apres_test);
}
// Prévisions faites APRÈS le test (depuis 2026), vérifiées sur la réalité : la preuve la plus récente
function renderVerif(v) {
  const box = $("#verif"), a = v && v.apres_test, t = v && v.test_2019_2025;
  if (!a || !a["3 mois"]) { box.hidden = true; return; }
  const years = [...new Set((v.origines || []).map((o) => o.slice(0, 4)))].join(", ");
  const span = (v.mois_verifies || []).map((m) => monthLabel(m, 0).short).join(" → ");
  const p1 = (x) => `${(x * 100).toFixed(1).replace(".", ",")}${NBSP}%`;     // une décimale : chiffres clés
  const ic = (x) => x.ic95 ? ` ; vraie valeur probablement entre ${share(x.ic95[0])} et ${share(x.ic95[1])}` : "";
  const card = (w) => {
    const x = a[w], ref = (t || {})[w];
    if (!x || !x.annoncees) return null;
    return el("div", { class: "kpi" }, el("div", { class: "v" }, p1(x.taux)),
      el("div", { class: "l" }, `des directions annoncées à ${w} étaient justes (${x.annoncees.toLocaleString("fr-FR")} annonces`
        + `${ic(x)})${ref ? `. Test 2019-2025 : ${p1(ref.taux)}` : ""}`));
  };
  const x3 = a["3 mois"];
  box.replaceChildren(
    el("p", { class: "verif-head" }, el("b", {}, `Vérifié en conditions réelles · ${years}`),
      el("span", { class: "muted small" }, ` prévisions faites fin janvier et fin juillet avec la règle publiée et les seules `
        + `données connues ce jour-là, comparées à la réalité (${span}). Aucun de ces mois n'avait servi à régler le système.`)),
    el("div", { class: "kpis" }, card("3 mois"), card("6 mois"),
      el("div", { class: "kpi" }, el("div", { class: "v" }, p1(x3.dans_fourchette_80)),
        el("div", { class: "l" }, "de la réalité dans la fourchette à 80 % (3 mois)")),
      x3.erreur_en_moins !== null ? el("div", { class: "kpi" }, el("div", { class: "v" }, `−${p1(x3.erreur_en_moins)}`),
        el("div", { class: "l" }, "d'erreur à 3 mois par rapport à « comme l'an dernier », en points d'évolution"
          + (t && t["3 mois"] ? ` (test 2019-2025, même calcul : −${p1(t["3 mois"].erreur_en_moins)})` : ""))) : null));
  box.hidden = false;
}

// ------------------------------------------------------------------ niveaux d'action
const LEVELS = { agir: "Agir maintenant", surveiller: "Surveiller", prudence: "Prudence : buzz probable",
                 recul: "En recul", neutre: "Rien à signaler" };
const LEVEL_ORDER = Object.keys(LEVELS);
const lv = (c) => c.niveau_action || { niveau: "neutre", libelle: LEVELS.neutre, score: null };
const byLevel = (a, b) => (LEVEL_ORDER.indexOf(lv(a).niveau) - LEVEL_ORDER.indexOf(lv(b).niveau))
  || ((lv(b).score ?? -9) - (lv(a).score ?? -9));
const levelTag = (n) => el("span", { class: `lv lv-${n}` }, LEVELS[n] || n);
// marché choisi (boissons, laitier…) : un arôme y est s'il a des produits dans ce marché
const inSegment = (seg) => !state.segment || !!(seg && seg.tous.some((x) => x.id === state.segment));
const shown = () => state.cards.filter((c) => inSegment(c.segment));

// ------------------------------------------------------------------ liste des arômes
function confidenceBadge(h) {
  if (!h.direction) return el("span", { class: "badge" }, "incertaine");
  const arrow = h.direction === "hausse" ? el("span", { class: "arrow-up", "aria-hidden": "true" }, "▲")
                                         : el("span", { class: "arrow-down", "aria-hidden": "true" }, "▼");
  return el("span", { class: "badge strong" }, arrow, `${h.direction} · ${h.confiance}`);
}
function renderList() {
  const q = $("#search").value.trim().toLowerCase();
  const sureOnly = $("#sure-only").checked;
  const items = shown().filter((c) => (!q || c.aroma_name.toLowerCase().includes(q) || c.flavor_id.includes(q))
                                          && (!sureOnly || lv(c).niveau !== "neutre"))
    .sort((a, b) => byLevel(a, b) || ((b.horizons[0].evolution ?? -9) - (a.horizons[0].evolution ?? -9)));
  $("#list-count").textContent = `${items.length} arômes${state.segment ? ` · ${state.meta.segments[state.segment]}` : ""} · classés par niveau d'action, puis par évolution prévue à 3 mois`;
  $("#list").replaceChildren(...items.map((c) => {
    const h = c.horizons[0];
    return el("li", {}, el("button", {
      "aria-current": state.current && state.current.flavor_id === c.flavor_id ? "true" : null,
      onclick: () => select(c.flavor_id, true),
    }, el("span", { class: "n" }, c.aroma_name), el("span", { class: "e" }, pct(h.evolution)),
       el("span", { class: "c" }, lv(c).niveau !== "neutre" ? levelTag(lv(c).niveau) : null,
         `3 mois · ${h.direction ? `${h.direction}, ${h.confiance}` : "direction incertaine"}`)));
  }));
}

// ------------------------------------------------------------------ graphique (SVG, sans bibliothèque)
const SVG = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}) {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
}
function niceTicks(lo, hi, n = 4) {
  const step0 = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= step0);
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}
function chart(c) {
  const cv = c.courbe;
  // Largeur réelle du conteneur : le texte du graphique garde sa taille sur téléphone
  const W = Math.round(Math.max(320, Math.min(720, ($("#detail").clientWidth || 720) - 34)));
  const H = W < 500 ? 240 : 300, L = 40, R = 12, T = 16, B = 34;
  const hist = cv.historique, fut = cv.prevision, n = hist.length + fut.length;
  const all = [...hist, ...cv.bas, ...cv.haut];
  let lo = Math.min(...all), hi = Math.max(...all);
  const pad = (hi - lo) * 0.08 || 5; lo = Math.max(0, lo - pad); hi += pad;
  const x = (i) => L + (i / (n - 1)) * (W - L - R);
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `Courbe de ${c.aroma_name} (${c.geo_label}) : 36 mois réels puis 12 mois prévus avec fourchette à 80 %` });
  for (const t of niceTicks(lo, hi)) {
    svg.append(s("line", { x1: L, x2: W - R, y1: y(t), y2: y(t), stroke: "var(--grid)", "stroke-width": 1 }));
    const lab = s("text", { x: L - 6, y: y(t) + 4, "text-anchor": "end", "font-size": 11, fill: "var(--text-3)" });
    lab.textContent = t; svg.append(lab);
  }
  // Repères d'années (janvier)
  for (let i = 0; i < n; i++) {
    const m = monthLabel(cv.debut_historique, i);
    if (m.month === 0) {
      const lab = s("text", { x: x(i), y: H - 12, "text-anchor": "middle", "font-size": 11, fill: "var(--text-3)" });
      lab.textContent = m.year; svg.append(lab);
      svg.append(s("line", { x1: x(i), x2: x(i), y1: H - B, y2: H - B + 4, stroke: "var(--text-3)" }));
    }
  }
  const k0 = hist.length - 1;
  // Fourchette à 80 % (part du dernier mois réel)
  const top = [[x(k0), y(hist[k0])], ...cv.haut.map((v, i) => [x(k0 + 1 + i), y(v)])];
  const bot = [[x(k0), y(hist[k0])], ...cv.bas.map((v, i) => [x(k0 + 1 + i), y(v)])].reverse();
  svg.append(s("polygon", { points: [...top, ...bot].map((p) => p.join(",")).join(" "), fill: "var(--band)" }));
  // Séparation réel / prévu
  svg.append(s("line", { x1: x(k0), x2: x(k0), y1: T, y2: H - B, stroke: "var(--text-3)", "stroke-dasharray": "2 4" }));
  const today = s("text", { x: x(k0) + 6, y: T + 10, "font-size": 11, fill: "var(--text-2)" });
  today.textContent = "prévision →"; svg.append(today);
  const path = (pts) => pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
  svg.append(s("path", { d: path(hist.map((v, i) => [x(i), y(v)])), fill: "none", stroke: "var(--series)",
                         "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  svg.append(s("path", { d: path([[x(k0), y(hist[k0])], ...fut.map((v, i) => [x(k0 + 1 + i), y(v)])]),
                         fill: "none", stroke: "var(--series)", "stroke-width": 2, "stroke-dasharray": "6 4",
                         "stroke-linecap": "round" }));
  svg.append(s("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, stroke: "var(--text-3)", "stroke-width": 1 }));
  // Survol : réticule + info-bulle
  const cross = s("line", { y1: T, y2: H - B, stroke: "var(--text-2)", "stroke-width": 1, visibility: "hidden" });
  const dot = s("circle", { r: 4.5, fill: "var(--series)", stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" });
  const hit = s("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" });
  svg.append(cross, dot, hit);
  const tip = $("#tip");
  const move = (ev) => {
    const box = svg.getBoundingClientRect();
    const px = (ev.clientX - box.left) * (W / box.width);
    const i = Math.max(0, Math.min(n - 1, Math.round(((px - L) / (W - L - R)) * (n - 1))));
    const isF = i > k0, v = isF ? fut[i - k0 - 1] : hist[i];
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(v)); dot.setAttribute("visibility", "visible");
    tip.replaceChildren(el("b", {}, monthLabel(cv.debut_historique, i).short), el("br"),
      isF ? `prévu : ${v} (fourchette ${cv.bas[i - k0 - 1]} à ${cv.haut[i - k0 - 1]})` : `réel : ${v}`);
    tip.hidden = false;
    const tx = Math.min(ev.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
    tip.style.left = `${tx}px`; tip.style.top = `${ev.clientY + 14}px`;
  };
  const leave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", leave);
  return svg;
}
function curveTable(c) {
  const cv = c.courbe, rows = [];
  cv.historique.forEach((v, i) => rows.push([monthLabel(cv.debut_historique, i).short, v, "", "", ""]));
  cv.prevision.forEach((v, i) => rows.push([monthLabel(cv.debut_prevision, i).short, "", v, cv.bas[i], cv.haut[i]]));
  return el("div", { class: "table-scroll" }, el("table", { class: "table" },
    el("thead", {}, el("tr", {}, el("th", {}, "Mois"), ...["Réel", "Prévu", "Bas (80 %)", "Haut (80 %)"]
      .map((h) => el("th", { class: "num" }, h)))),
    el("tbody", {}, rows.map((r) => el("tr", {}, el("td", {}, r[0]), r.slice(1).map((v) => el("td", { class: "num" }, v)))))));
}

// ------------------------------------------------------------------ fiche détaillée
function horizonTile(h) {
  const conf = h.justesse_mesuree !== null && h.justesse_mesuree !== undefined
    ? `direction « ${h.confiance} » (fourchette Chronos) : juste à ${share(h.justesse_mesuree)} sur 2019-2025`
    : h.horizon === "12 mois" ? "à 12 mois, aucune direction n'est tranchée"
    : "fourchette des deux côtés de zéro : direction non tranchée";
  return el("div", { class: "hz" }, el("div", { class: "t" }, `Dans ${h.horizon}`),
    el("div", { class: "v" }, pct(h.evolution)), confidenceBadge(h),
    el("div", { class: "r" }, `fourchette à 80 % : ${pct(h.fourchette_80.bas)} à ${pct(h.fourchette_80.haut)}`),
    el("div", { class: "r" }, conf));
}
function renderDetail() {
  const c = state.current, box = $("#detail");
  if (!c) { box.replaceChildren(el("p", { class: "muted" }, "Choisissez un arôme.")); return; }
  const parts = [el("div", { class: "detail-head" }, el("h2", {}, c.aroma_name),
    el("span", { class: "muted small" }, `${c.segment ? `${c.segment.libelle} · ` : ""}${c.geo_label} · données jusqu'à ${c.donnees_jusqu_a} · comparé aux mêmes mois un an avant`))];
  if (c.courbe) {
    parts.push(el("div", { class: "chart-box" }, state.tableView ? curveTable(c) : chart(c)),
      el("div", { class: "chart-legend" }, el("span", {}, el("span", { class: "sw" }), "réel"),
        el("span", {}, el("span", { class: "sw dash" }), "prévu"),
        el("span", {}, el("span", { class: "sw band" }), "fourchette à 80 %"),
        el("span", {}, "indice : 100 = moyenne des 12 derniers mois"),
        el("button", { class: "linkbtn", onclick: () => { state.tableView = !state.tableView; renderDetail(); } },
          state.tableView ? "voir la courbe" : "voir en tableau")));
  }
  const a = lv(c), pl = c.produits_lances;
  parts.push(el("div", { class: `action lv-box-${a.niveau}` }, el("div", { class: "action-head" }, levelTag(a.niveau),
      a.fiabilite_mesuree !== null && a.fiabilite_mesuree !== undefined
        ? el("span", { class: "muted small" }, `fiabilité mesurée : ${share(a.fiabilite_mesuree)} (${a.preuve}, ${a.horizon_fiabilite})`)
        : null),
    el("p", {}, a.raison),
    // « Agir » à côté d'un chiffre négatif : deux références différentes, à expliquer (pas une contradiction)
    a.niveau === "agir" && c.horizons.some((h) => h.evolution !== null && h.evolution < 0)
      ? el("p", { class: "note" }, "Pourquoi « agir » avec une prévision négative ? Le verdict « durable » compare "
        + "au niveau d'AVANT la hausse : 10 à 12 mois après l'alerte, l'arôme garde au moins la moitié de son gain. "
        + "Les prévisions comparent aux mêmes mois de l'AN DERNIER, souvent en pleine hausse. Une hausse peut donc "
        + "s'installer tout en restant sous son pic.") : null,
    pl ? el("p", { class: "note" }, `Produits déjà lancés (Open Food Facts, ${pl.periode}) : ${pl.nouveaux_produits_12_mois.toLocaleString("fr-FR")} `
      + `nouveaux produits citent ${c.aroma_name}, soit ${(pl.part_12_mois * 100).toLocaleString("fr-FR", { maximumFractionDigits: 2 })}${NBSP}% des nouveaux produits`
      + (pl.part_12_mois_avant !== null ? ` (${(pl.part_12_mois_avant * 100).toLocaleString("fr-FR", { maximumFractionDigits: 2 })}${NBSP}% un an avant)` : "")
      + ". Contexte seulement : ce chiffre ne sert pas à prévoir.") : null));
  parts.push(el("div", { class: "horizons" }, c.horizons.map(horizonTile)));
  const d = c.durabilite_hausse_en_cours;
  if (d) {
    parts.push(el("div", { class: "panel" }, el("h3", {}, "Hausse en cours : durable ou buzz ?"),
      el("p", {}, `Hausse repérée en ${d.hausse_depuis}. Verdict (${d.avis}) : `, el("b", {}, d.verdict),
        d.probabilite_durable !== null ? ` · probabilité d'être durable ${share(d.probabilite_durable)}` : "",
        d.justesse_mesuree ? ` · ce type de verdict était juste ${share(d.justesse_mesuree)} du temps sur 2019-2025.`
                           : " · pas de verdict tranché.")));
  }
  if (c.radar_diffusion && c.radar_diffusion.length) {
    parts.push(el("div", { class: "panel" }, el("h3", {}, "Signal de diffusion"),
      c.radar_diffusion.map((r) => el("p", {}, `${c.aroma_name} vient de décoller en ${geoLabel(r.decollage_pays)} `
        + `(${r.decollage_mois}), un pays qui précède souvent ${c.geo_label} d'environ ${r.avance_typique_mois} mois. `
        + `Sur 2019-2025, ce type de décollage a été suivi dans ${share(r.suivi_12_mois_mesure)} des cas `
        + `(${share(r.taux_de_base)} au hasard).`))));
  }
  const cp = countriesPanel(c);
  if (cp) parts.push(cp);
  const sc = c.scenarios;
  if (sc) {
    const k = [["haut", "Scénario haut"], ["central", "Scénario central"], ["bas", "Scénario bas"]];
    parts.push(el("div", { class: "panel" }, el("h3", {}, "Trois scénarios à 12 mois"),
      el("div", { class: "cards" }, k.map(([key, title]) => el("div", { class: "card" },
        el("h3", {}, el("span", {}, title), el("span", {}, pct(sc.chiffres[key]))), el("div", {}, sc.textes[key].replace(/^Scénario (haut|central|bas)\s*:\s*/i, ""))))),
      el("p", {}, el("b", {}, "À surveiller : "), sc.textes.a_surveiller),
      el("p", { class: "note" }, sc.generated_by === "llm"
        ? `Texte rédigé en local par ${sc.model} (modèle open source, via Ollama) à partir des seuls chiffres ci-dessus, puis contrôlé automatiquement.`
        : "Texte calculé automatiquement à partir des chiffres ci-dessus.")));
  }
  box.replaceChildren(...parts);
}

// ------------------------------------------------------------------ ce mois-ci (pays choisi)
function renderMonth() {
  const cards = shown(), h3 = (c) => c.horizons[0];
  const item = (c, value) => el("li", {}, el("button", { title: lv(c).raison, onclick: () => { select(c.flavor_id, true); $("#detail").scrollIntoView({ behavior: "smooth", block: "start" }); } },
    el("span", {}, c.aroma_name), el("span", {}, value)));
  const of = (n) => cards.filter((c) => lv(c).niveau === n).sort(byLevel);
  const value = (c) => {
    const a = lv(c), d = c.durabilite_hausse_en_cours || {};
    if (a.niveau === "agir") return `${share(d.probabilite_durable)} durable`;
    if (a.niveau === "prudence") return `${share(1 - d.probabilite_durable)} buzz`;
    if (a.niveau === "surveiller" && !h3(c).direction && (c.radar_diffusion || []).length)
      return `décollé : ${geoLabel(c.radar_diffusion[0].decollage_pays)}`;
    return `${pct(h3(c).evolution)} à 3 mois`;
  };
  const fiab = (list) => {
    const f = list.map((c) => lv(c).fiabilite_mesuree).filter((x) => x !== null && x !== undefined);
    if (!f.length) return "";
    const lo = share(Math.min(...f)), hi = share(Math.max(...f));
    return lo === hi ? `juste ${lo}` : `juste ${lo} à ${hi}`;
  };
  const col = (n, hint) => {
    const list = of(n);
    return el("div", { class: `col lv-box-${n}` },
      el("h3", {}, levelTag(n), el("span", { class: "muted small" }, `${list.length}`)),
      el("p", { class: "hint" }, hint, list.length && fiab(list) ? ` · sur 2019-2025 : ${fiab(list)}` : ""),
      list.length ? el("ol", {}, list.slice(0, 8).map((c) => item(c, value(c)))) : el("p", { class: "empty" }, "aucun ce mois-ci"));
  };
  const pv = ((state.meta.fiabilite || {}).niveaux_action || {}).hausse_3_mois_vers_12_mois;
  const ts = pv && pv["apres_hausse_très_sûre_3_mois"];
  $("#month-geo").textContent = `· ${geoLabel(state.geo)}${state.segment ? ` · ${state.meta.segments[state.segment]}` : ""}, données jusqu'à ${state.meta.donnees_jusqu_a}`;
  $("#month").replaceChildren(
    col("agir", "hausse en cours jugée durable"),
    col("surveiller", "signal court terme ou pays en avance"),
    col("prudence", "hausse probablement passagère"),
    col("recul", "baisse sûre à 3 mois"),
    el("p", { class: "note", style: "grid-column: 1 / -1" },
      "Chaque arôme est rangé dans un seul niveau, avec les seuls signaux validés sur le passé. ",
      ts ? `Une hausse sûre à 3 mois ne suffit pas pour agir : sur 2019-2025, après une hausse « très sûre », l'intérêt n'était plus haut un an après que ${share(ts.plus_haut_a_12_mois)} du temps (${share(pv.plus_haut_a_12_mois_au_hasard)} au hasard). C'est pourquoi « Agir » repose sur le verdict de durabilité.` : ""));
}

// ------------------------------------------------------------------ comparaison entre pays (arôme choisi)
function countriesPanel(c) {
  const all = (state.aromes || {})[c.flavor_id];
  if (!all || all.pays.length < 2) return null;
  const rows = [...all.pays].sort((a, b) => (b.e3 ?? -9) - (a.e3 ?? -9));
  // chiffre en haut, direction sûre en petit dessous : colonnes alignées, rien ne déborde
  const dir = (e, d, conf) => [pct(e), d ? el("div", { class: "cell-sub" }, `${d}${conf ? ` ${conf}` : ""}`) : null];
  return el("div", { class: "panel" }, el("h3", {}, `${c.aroma_name} dans les ${rows.length} pays`),
    el("div", { class: "table-scroll" }, el("table", { class: "table" },
      el("thead", {}, el("tr", {}, ["Pays", "Dans 3 mois", "Dans 6 mois", "Dans 12 mois", "Que faire"]
        .map((x, i) => el("th", { class: i >= 1 && i <= 3 ? "num" : null }, x)))),
      el("tbody", {}, rows.map((r) => el("tr", { class: r.geo === state.geo ? "here" : null },
        el("td", {}, r.geo === state.geo ? geoLabel(r.geo)
          : el("button", { class: "linkbtn", onclick: () => loadGeo(r.geo, c.flavor_id) }, geoLabel(r.geo))),
        el("td", { class: "num" }, dir(r.e3, r.d3, r.c3)), el("td", { class: "num" }, dir(r.e6, r.d6)),
        el("td", { class: "num" }, pct(r.e12)),
        el("td", {}, r.niv && r.niv !== "neutre" ? levelTag(r.niv) : "—")))))),
    regionSummary(rows),
    el("p", { class: "note" }, "Évolutions comparées aux mêmes mois un an avant. Cliquer sur un pays ouvre sa fiche."));
}
function regionSummary(rows) {
  const regs = state.meta.regions || {};
  const lines = Object.values(regs).map((r) => {
    const here = rows.filter((x) => r.pays.includes(x.geo));
    if (!here.length) return null;
    const parts = ["agir", "surveiller", "prudence", "recul"].map((n) => {
      const g = here.filter((x) => x.niv === n).map((x) => geoLabel(x.geo));
      return g.length ? el("span", {}, levelTag(n), g.join(", ")) : null;
    }).filter(Boolean);
    return el("li", {}, el("b", {}, `${r.libelle} (${here.length} pays suivis) : `),
      parts.length ? parts : el("span", { class: "muted" }, "rien à signaler"));
  }).filter(Boolean);
  return lines.length ? el("ul", { class: "regions" }, lines) : null;
}

// ------------------------------------------------------------------ export CSV (liste du pays choisi)
function downloadCsv() {
  const head = ["arome", "pays", "donnees_jusqu_a", "evolution_3_mois", "direction_3_mois", "confiance_3_mois",
    "bas_80_3_mois", "haut_80_3_mois", "evolution_6_mois", "direction_6_mois", "evolution_12_mois", "bas_80_12_mois",
    "haut_80_12_mois", "hausse_en_cours_verdict", "probabilite_durable", "niveau_action", "raison",
    "fiabilite_mesuree_niveau"];
  const num = (x) => (x === null || x === undefined) ? "" : String(Math.round(x * 1000) / 10).replace(".", ",");
  const q = (x) => `"${String(x ?? "").replace(/"/g, '""')}"`;
  const lines = [...state.cards].sort(byLevel).map((c) => {
    const [a, b, d] = c.horizons, du = c.durabilite_hausse_en_cours || {};
    return [q(c.aroma_name), q(c.geo_label), q(c.donnees_jusqu_a), num(a.evolution), q(a.direction), q(a.confiance),
      num(a.fourchette_80.bas), num(a.fourchette_80.haut), num(b.evolution), q(b.direction), num(d.evolution),
      num(d.fourchette_80.bas), num(d.fourchette_80.haut), q(du.verdict), num(du.probabilite_durable),
      q(lv(c).libelle), q(lv(c).raison), num(lv(c).fiabilite_mesuree)].join(";");
  });
  // point-virgule et BOM : s'ouvre directement dans Excel en français ; valeurs en %
  const blob = new Blob(["﻿" + [head.join(";"), ...lines].join("\r\n")], { type: "text/csv;charset=utf-8" });
  const a = el("a", { href: URL.createObjectURL(blob), download: `flavortrends_${state.geo}_${state.meta.donnees_jusqu_a}.csv` });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

// ------------------------------------------------------------------ radar global
function renderRadar() {
  // Seules les paires qui ont battu le hasard sur 2019-2025 sont montrées
  const beat = state.radar.filter((r) => r.suivi_12_mois_mesure !== null && r.taux_de_base !== null
                                         && r.suivi_12_mois_mesure > r.taux_de_base);
  const rows = beat.slice(0, 40);
  $("#radar-note").textContent = `${beat.length} signaux montrés sur ${state.radar.length} : les paires de pays qui `
    + "n'ont pas fait mieux que le hasard sur 2019-2025 sont masquées.";
  $("#radar").replaceChildren(
    el("thead", {}, el("tr", {}, ["Arôme", "A décollé en", "Pays à surveiller", "Avance typique", "Suivi mesuré", "Au hasard"]
      .map((h, i) => el("th", { class: i >= 3 ? "num" : null }, h)))),
    el("tbody", {}, rows.map((r) => el("tr", {}, el("td", {}, r.aroma_name),
      el("td", {}, `${geoLabel(r.decollage_pays)} (${r.decollage_mois})`), el("td", {}, geoLabel(r.a_surveiller_pays)),
      el("td", { class: "num" }, `${r.avance_typique_mois} mois`), el("td", { class: "num" }, share(r.suivi_12_mois_mesure)),
      el("td", { class: "num" }, share(r.taux_de_base))))));
}

// ------------------------------------------------------------------ étude de cas (rejeu du test 2019-2025)
function renderCase(e) {
  const rs = e.resume_test, rows = e.previsions_avec_direction;
  const n = rows.length, ok = rows.filter((r) => r.juste).length;
  const r3 = rs["3 mois"] || {};
  const jan25 = rows.filter((r) => r.origine === "2025-01" && r.fenetre === "3 mois");
  const table = (list) => el("div", { class: "table-scroll" }, el("table", { class: "table" },
    el("thead", {}, el("tr", {}, ["Origine", "Pays", "Horizon", "Annoncé", "Prévu", "Réel", "Juste ?"]
      .map((x, i) => el("th", { class: i >= 4 && i <= 5 ? "num" : null }, x)))),
    el("tbody", {}, list.map((r) => el("tr", {}, el("td", {}, r.origine), el("td", {}, geoLabel(r.geo)),
      el("td", {}, r.fenetre), el("td", {}, `${r.direction} (${r.confiance})`), el("td", { class: "num" }, pct(r.prevu)),
      el("td", { class: "num" }, pct(r.reel)), el("td", {}, r.juste ? "oui" : "non"))))));
  $("#case-body").replaceChildren(
    el("p", { class: "muted" }, `${e.aroma_name} : chaque prévision du test 2019-2025 rejouée avec les seules données `
      + "connues à sa date et la règle publiée aujourd'hui."),
    el("div", { class: "kpis" },
      el("div", { class: "kpi" }, el("div", { class: "v" }, `${ok} / ${n}`),
        el("div", { class: "l" }, "directions « sûres » ou « très sûres » justes")),
      el("div", { class: "kpi" }, el("div", { class: "v" }, `${Math.round(r3.erreur_moyenne_points)} pts`),
        el("div", { class: "l" }, `d'erreur moyenne à 3 mois, contre ${Math.round(r3.erreur_comme_l_an_dernier_points)} pour « comme l'an dernier »`)),
      el("div", { class: "kpi" }, el("div", { class: "v" }, share(r3.dans_fourchette)),
        el("div", { class: "l" }, `des cas dans la fourchette à 80 % à 3 mois (${share((e.couverture_tous_aromes || {})["3 mois"])} `
          + "pour l'ensemble des arômes) : les vagues du matcha ont souvent dépassé la fourchette"))),
    jan25.length ? el("p", {}, "En janvier 2025, avant la vague, le système annonçait déjà une hausse :") : null,
    jan25.length ? table(jan25) : null,
    el("details", {}, el("summary", {}, `Voir les ${n} prévisions tranchées`), table(rows)),
    el("p", { class: "note" }, "Limite mesurée : sur le matcha, arôme à la croissance exceptionnelle (×3 à ×9 en cinq ans selon les "
      + "pays), le système a vu la direction des vagues mais pas toujours leur ampleur. Sur l'ensemble des arômes, quand il "
      + "annonce une forte hausse, l'ampleur réelle est en moyenne celle annoncée."));
  $("#case").hidden = false;
}

// ------------------------------------------------------------------ machine à remonter le temps (test 2019-2025 rejoué)
const MONTHS_LONG = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
  "novembre", "décembre"];
const TM_WIN = { "3 mois": [1, 3], "6 mois": [4, 6], "12 mois": [10, 12] };
const tm = { idx: null, cache: {}, f: null, data: null, o: null, geo: null, shown: false, timer: null, tally: null,
             animate: false };
const ymParts = (ym) => ym.split("-").map(Number);
const ymIndex = (debut, ym) => { const [a, b] = ymParts(debut), [y, m] = ymParts(ym); return (y - a) * 12 + (m - b); };
function ymAt(ym, i, long) {
  const [y, m] = ymParts(ym), d = new Date(y, m - 1 + i, 1);
  return `${(long ? MONTHS_LONG : MONTHS)[d.getMonth()]} ${d.getFullYear()}`;
}
const tmRow = (row) => row ? Object.fromEntries(tm.data.champs.map((k, i) => [k, row[i]])) : null;
const tmGeoLabel = (g) => g === "WORLD" ? "Monde" : geoLabel(g);
const tmGeos = () => ["WORLD", ...tm.idx.aromes[tm.f].pays.filter((g) => g !== "WORLD")].filter((g) => tm.data.previsions[g]);
const arrow = (d) => d === "hausse" ? "↑" : d === "baisse" ? "↓" : "·";
const reduced = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

function tmOrigins() {            // dates disponibles pour cet arôme dans ce pays
  const p = tm.data.previsions[tm.geo] || {};
  return tm.idx.origines.filter((o) => p[o]);
}
async function tmLoad(f) {
  if (!tm.cache[f]) tm.cache[f] = await getJSON(`data/machine/${f}.json`);
  tm.f = f; tm.data = tm.cache[f];
}
function tmWindows(k) {
  const p = tm.data.previsions[tm.geo][tm.o] || {}, T = ymIndex(tm.data.debut, tm.o);
  return Object.entries(TM_WIN).map(([w, [a, b]]) => {
    const r = tmRow(p[w]);
    if (!r) return null;
    const L = r.base * k;
    return { w, a: T + a, b: T + b, r, lvl: L * (1 + r.prevu), lo: L * (1 + r.bas), hi: L * (1 + r.haut),
             real: L * (1 + r.reel) };
  }).filter(Boolean);
}
function tmChart() {
  const d = tm.data, curve = d.courbes[tm.geo], T = ymIndex(d.debut, tm.o);
  const W = Math.round(Math.max(320, Math.min(1100, $("#tm-chart").clientWidth || 900)));
  const i0 = Math.max(0, T - (W < 560 ? 24 : 36)), i1 = Math.min(curve.length - 1, T + 12);   // téléphone : 2 ans
  const known = curve.slice(Math.max(0, T - 11), T + 1).filter((v) => v !== null);
  const k = known.length ? 100 / (known.reduce((a, b) => a + b, 0) / known.length || 1) : 1;
  const val = (i) => (curve[i] === null || curve[i] === undefined) ? null : +(curve[i] * k).toFixed(1);
  const wins = tmWindows(k);
  const H = W < 500 ? 250 : 320, L = 40, R = 14, Tp = 26, B = 34;
  const vis = [];                      // l'axe n'inclut la réalité future qu'une fois révélée : aucun indice caché
  for (let i = i0; i <= (tm.shown ? i1 : T); i++) if (val(i) !== null) vis.push(val(i));
  wins.forEach((w) => { vis.push(w.lo, w.hi, w.lvl); if (tm.shown) vis.push(w.real); });
  let lo = Math.min(...vis), hi = Math.max(...vis);
  const pad = (hi - lo) * 0.08 || 5; lo = Math.max(0, lo - pad); hi += pad;
  const n = T + 12 - i0;
  const x = (i) => L + ((i - i0) / n) * (W - L - R);
  const y = (v) => Tp + (1 - (v - lo) / (hi - lo)) * (H - Tp - B);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `${d.nom}, ${tmGeoLabel(tm.geo)} : recherches connues jusqu'à ${ymAt(tm.o, 0, true)}, prévisions à 3, 6 `
      + `et 12 mois${tm.shown ? ", puis ce qui s'est passé" : ""}` });
  for (const t of niceTicks(lo, hi)) {
    svg.append(s("line", { x1: L, x2: W - R, y1: y(t), y2: y(t), stroke: "var(--grid)", "stroke-width": 1 }));
    const lab = s("text", { x: L - 6, y: y(t) + 4, "text-anchor": "end", "font-size": 11, fill: "var(--text-3)" });
    lab.textContent = t; svg.append(lab);
  }
  const [y0, m0] = ymParts(d.debut);
  for (let i = i0; i <= T + 12; i++) {
    const dt = new Date(y0, m0 - 1 + i, 1);
    if (dt.getMonth() === 0) {
      const lab = s("text", { x: x(i), y: H - 12, "text-anchor": "middle", "font-size": 11, fill: "var(--text-3)" });
      lab.textContent = dt.getFullYear(); svg.append(lab);
      svg.append(s("line", { x1: x(i), x2: x(i), y1: H - B, y2: H - B + 4, stroke: "var(--text-3)" }));
    }
  }
  const step = (W - L - R) / n;
  for (const w of wins) {               // fourchette à 80 % + prévision (moyenne de la fenêtre)
    const xa = x(w.a) - step / 2, xb = x(w.b) + step / 2;
    svg.append(s("rect", { x: xa, y: y(w.hi), width: Math.max(4, xb - xa), height: Math.max(2, y(w.lo) - y(w.hi)),
                           rx: 4, fill: "var(--band)" }));
    svg.append(s("line", { x1: xa, x2: xb, y1: y(w.lvl), y2: y(w.lvl), stroke: "var(--series)", "stroke-width": 2,
                           "stroke-dasharray": "5 3", "stroke-linecap": "round" }));
    const lab = s("text", { x: (xa + xb) / 2, y: y(w.hi) - 6, "text-anchor": "middle", "font-size": 11,
                            fill: "var(--text-2)" });
    lab.textContent = w.w.replace(" mois", " m"); svg.append(lab);
  }
  svg.append(s("line", { x1: x(T), x2: x(T), y1: Tp - 10, y2: H - B, stroke: "var(--text-2)", "stroke-dasharray": "2 4" }));
  const today = s("text", { x: x(T) - 6, y: Tp - 12, "text-anchor": "end", "font-size": 11, "font-weight": 600,
                            fill: "var(--text-2)" });
  today.textContent = `connu jusqu'à ${ymAt(tm.o, 0)}`; svg.append(today);
  const path = (from, to) => {
    let dd = "", pen = false;
    for (let i = from; i <= to; i++) {
      const v = val(i);
      if (v === null) { pen = false; continue; }
      dd += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true;
    }
    return dd;
  };
  svg.append(s("path", { d: path(i0, T), fill: "none", stroke: "var(--series)", "stroke-width": 2,
                         "stroke-linejoin": "round", "stroke-linecap": "round" }));
  let real = null;
  if (tm.shown) {
    real = s("path", { d: path(T, i1), fill: "none", stroke: "var(--reveal)", "stroke-width": 2.5, class: "tm-path",
                       "stroke-linejoin": "round", "stroke-linecap": "round" });
    svg.append(real);
    for (const w of wins) svg.append(s("circle", { cx: (x(w.a) + x(w.b)) / 2, cy: y(w.real), r: 4.5,
                                                   fill: "var(--reveal)", stroke: "var(--surface)", "stroke-width": 2 }));
  }
  svg.append(s("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, stroke: "var(--text-3)", "stroke-width": 1 }));
  // Survol : réticule + info-bulle (la réalité future reste cachée tant qu'elle n'est pas révélée)
  const cross = s("line", { y1: Tp, y2: H - B, stroke: "var(--text-2)", "stroke-width": 1, visibility: "hidden" });
  const dot = s("circle", { r: 4.5, stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" });
  const hit = s("rect", { x: L, y: Tp, width: W - L - R, height: H - Tp - B, fill: "transparent" });
  svg.append(cross, dot, hit);
  const tip = $("#tip");
  const move = (ev) => {
    const box = svg.getBoundingClientRect();
    const px = (ev.clientX - box.left) * (W / box.width);
    const i = Math.max(i0, Math.min(T + 12, Math.round(i0 + ((px - L) / (W - L - R)) * n)));
    const v = (i <= T || tm.shown) ? val(i) : null;
    const w = wins.find((q) => i >= q.a && i <= q.b);
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
    if (v !== null) {
      dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(v)); dot.setAttribute("visibility", "visible");
      dot.setAttribute("fill", i > T ? "var(--reveal)" : "var(--series)");
    } else dot.setAttribute("visibility", "hidden");
    const lines = [el("b", {}, ymAt(d.debut, i)), el("br"),
      i <= T ? `connu ce jour-là : ${v ?? "n.d."}` : tm.shown ? `réel : ${v ?? "n.d."}` : "réel : ? (pas encore révélé)"];
    if (w) lines.push(el("br"), `prévu sur ${w.w} : ${Math.round(w.lvl)} (fourchette ${Math.round(w.lo)} à ${Math.round(w.hi)})`);
    tip.replaceChildren(...lines); tip.hidden = false;
    const tx = Math.min(ev.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
    tip.style.left = `${tx}px`; tip.style.top = `${ev.clientY + 14}px`;
  };
  const leave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", leave);
  $("#tm-chart").replaceChildren(svg);
  if (real && tm.animate && !reduced()) {    // la réalité se dessine à partir du jour J
    const len = real.getTotalLength();
    real.style.strokeDasharray = `${len}`; real.style.strokeDashoffset = `${len}`;
    real.getBoundingClientRect();
    requestAnimationFrame(() => { real.style.strokeDashoffset = "0"; });
  }
  tm.animate = false;
}
function tmVerdict(r) {
  if (!tm.shown) return el("div", { class: "verdict hidden-q" }, "réel : ?");
  const dir = r.direction
    ? (r.juste ? el("span", { class: "ok" }, "✓ direction juste") : el("span", { class: "ko" }, "✗ direction fausse"))
    : el("span", { class: "muted" }, "rien d'annoncé");
  return el("div", { class: "verdict" }, el("div", {}, "réel : ", el("span", { class: "big" }, pct(r.reel))), dir,
    el("div", { class: "r" }, r.dans_fourchette ? "dans la fourchette à 80 %" : "hors de la fourchette à 80 %"));
}
function tmTiles() {
  const p = tm.data.previsions[tm.geo][tm.o] || {};
  $("#tm-verdicts").replaceChildren(...Object.entries(TM_WIN).map(([w, [a, b]]) => {
    const r = tmRow(p[w]);
    if (!r) return el("div", { class: "hz" }, el("div", { class: "t" }, `Dans ${w}`), el("div", { class: "r" }, "pas de prévision"));
    const ann = r.direction
      ? el("span", { class: "badge strong" }, `${arrow(r.direction)} ${r.direction} ${r.confiance}`)
      : el("span", { class: "badge" }, w === "12 mois" ? "jamais de direction à 12 mois" : "direction non tranchée");
    return el("div", { class: "hz" },
      el("div", { class: "t" }, `Dans ${w} (${ymAt(tm.o, a)} à ${ymAt(tm.o, b)})`),
      el("div", { class: "v" }, pct(r.prevu)), ann,
      el("div", { class: "r" }, `annoncé ce jour-là, vs les mêmes mois un an avant ; fourchette ${pct(r.bas)} à ${pct(r.haut)}`),
      tmVerdict(r));
  }));
  const rs = ["3 mois", "6 mois"].map((w) => tmRow(p[w]));
  $("#tm-note").textContent = tm.shown && rs.some((r) => r && r.rupture)
    ? "La série tombe presque à zéro : rupture probable de la série Google plutôt qu'une vraie tendance." : "";
}
function tmGrid() {
  let ann = 0, ok = 0;
  $("#tm-grid").replaceChildren(...tmGeos().map((g) => {
    const r = tmRow((tm.data.previsions[g][tm.o] || {})["3 mois"]);
    if (!r) return null;
    if (r.direction) { ann++; ok += r.juste ? 1 : 0; }
    const a = r.direction ? `${arrow(r.direction)} ${r.direction} ${r.confiance}, ${pct(r.prevu)}` : `· non tranchée, ${pct(r.prevu)}`;
    const res = !tm.shown ? el("span", { class: "r hidden-q" }, "réel : ?")
      : el("span", { class: "r flip" }, `réel ${pct(r.reel)} `,
        r.direction ? (r.juste ? el("span", { class: "ok" }, "✓ juste") : el("span", { class: "ko" }, "✗ fausse")) : null);
    return el("button", { type: "button", "aria-current": g === tm.geo ? "true" : "false",
                          onclick: () => { tmStop(); tm.geo = g; tmRender(); } },
      el("span", { class: "g" }, tmGeoLabel(g)), el("span", { class: "a" }, a), res);
  }).filter(Boolean));
  return { ann, ok };
}
function tmScore(cell) {
  const day = tm.idx.par_origine[tm.o], g = tm.idx.global, nA = Object.keys(tm.idx.aromes).length;
  const box = (v, l) => el("div", { class: "kpi" }, el("div", { class: "v" }, v), el("div", { class: "l" }, l));
  const fr = (x) => x.toLocaleString("fr-FR");
  const wave = (tm.idx.vagues || []).find((v) => v.flavor_id === tm.f && v.origine === tm.o);
  const out = [
    box(tm.shown ? `${cell.ok} / ${cell.ann}` : `? / ${cell.ann}`,
        `directions annoncées à 3 mois pour ${tm.data.nom} ce jour-là (tous pays) : justes`),
    box(tm.shown ? `${fr(day["3 mois"].justes)} / ${fr(day["3 mois"].annoncees)}` : `? / ${fr(day["3 mois"].annoncees)}`,
        `même date, les ${nA} arômes dans tous les pays : directions à 3 mois justes`),
    box(share(g["3 mois"].justes / g["3 mois"].annoncees),
        `de directions justes à 3 mois sur les ${tm.idx.origines.length} dates du test (${fr(g["3 mois"].annoncees)} annoncées) ; `
        + `${share(g["6 mois"].justes / g["6 mois"].annoncees)} à 6 mois`)];
  if (wave && tm.shown) out.unshift(box(`${wave.vus_a_l_avance} / ${wave.pays_en_vague}`,
    `pays où les recherches ont vraiment ${wave.sens === "hausse" ? "bondi" : "chuté"} de plus de 30 % : `
    + `${wave.sens} annoncée à l'avance dans ${wave.vus_a_l_avance}. Les autres n'avaient pas de direction tranchée.`));
  if (tm.tally && tm.tally.n) out.push(box(`${tm.tally.ok} / ${tm.tally.n}`,
    `pendant la lecture, ${tm.data.nom} (${tmGeoLabel(tm.geo)}) : directions à 3 et 6 mois justes`));
  $("#tm-score").replaceChildren(...out);
}
function tmRender() {
  const os = tmOrigins();
  if (!os.includes(tm.o)) tm.o = os[os.length - 1];
  $("#tm-f").value = tm.f;
  $("#tm-g").replaceChildren(...tmGeos().map((g) => el("option", { value: g }, tmGeoLabel(g))));
  $("#tm-g").value = tm.geo;
  $("#tm-o").replaceChildren(...os.map((o) => el("option", { value: o }, `fin ${ymAt(o, 0, true)}`)));
  $("#tm-o").value = tm.o;
  $("#tm-clock").replaceChildren("Nous sommes début ", el("b", {}, ymAt(tm.o, 1, true)), ".",
    el("span", { class: "muted" }, `Le système connaît les recherches jusqu'à ${ymAt(tm.o, 0, true)}, rien après. `
      + (tm.shown ? "Voici ce qui s'est passé ensuite." : "Que va-t-il se passer ?")));
  $("#tm-legend").replaceChildren(
    el("span", {}, el("i", { class: "sw" }), "recherches connues ce jour-là (indice 100 = 12 derniers mois)"),
    el("span", {}, el("i", { class: "sw band" }), "prévision et fourchette à 80 %"),
    el("span", {}, el("i", { class: "sw reveal" }), tm.shown ? "ce qui s'est vraiment passé" : "ce qui s'est passé : à révéler"));
  $("#tm-reveal").textContent = tm.shown ? "Cacher la suite" : "Révéler la suite";
  for (const b of document.querySelectorAll("#tm-waves .chip"))
    b.setAttribute("aria-pressed", b.dataset.f === tm.f && b.dataset.o === tm.o ? "true" : "false");
  tmChart(); tmTiles(); tmScore(tmGrid());
}
function tmDefaultGeo() {               // monde, sinon le pays au plus fort volume : jamais choisi sur la réussite
  if ((tm.data.previsions.WORLD || {})[tm.o]) return "WORLD";
  const cands = Object.keys(tm.data.previsions).filter((g) => g !== "WORLD" && tm.data.previsions[g][tm.o]);
  const base = (g) => (tmRow(tm.data.previsions[g][tm.o]["3 mois"]) || { base: 0 }).base;
  return cands.sort((a, b) => base(b) - base(a))[0] || "WORLD";
}
async function tmGo(f, o, pickGeo) {
  await tmLoad(f);
  if (o) tm.o = o;
  tm.shown = false;
  if (pickGeo || !tm.data.previsions[tm.geo]) tm.geo = tmDefaultGeo();
  tmRender();
}
function tmReveal(force) {
  tm.shown = force === undefined ? !tm.shown : force;
  tm.animate = tm.shown;
  tmRender();
}
function tmStop() {
  if (tm.timer) clearTimeout(tm.timer);
  tm.timer = null; tm.tally = null;
  $("#tm-play").textContent = "▶ Rejouer 2019 → 2025";
}
function tmPlay() {
  if (tm.timer) { tmStop(); tmRender(); return; }
  const os = tmOrigins();
  let k = 0;
  tm.tally = { n: 0, ok: 0 };
  $("#tm-play").textContent = "⏸ Arrêter";
  const next = () => {
    if (k >= os.length) { tm.timer = null; $("#tm-play").textContent = "▶ Rejouer 2019 → 2025"; return; }
    tm.o = os[k++]; tm.shown = false; tmRender();
    tm.timer = setTimeout(() => {
      const p = tm.data.previsions[tm.geo][tm.o] || {};
      for (const w of ["3 mois", "6 mois"]) {
        const r = tmRow(p[w]);
        if (r && r.direction) { tm.tally.n++; tm.tally.ok += r.juste ? 1 : 0; }
      }
      tmReveal(true);
      tm.timer = setTimeout(next, 2400);
    }, 1500);
  };
  next();
}
async function initMachine() {
  tm.idx = await getJSON("data/machine/index.json");
  const names = Object.entries(tm.idx.aromes).sort((a, b) => a[1].nom.localeCompare(b[1].nom, "fr"));
  $("#tm-f").replaceChildren(...names.map(([key, v]) => el("option", { value: key }, v.nom)));
  $("#tm-waves").replaceChildren(el("span", { class: "muted small", style: "align-self:center" }, "Grandes vagues du test :"),
    ...tm.idx.vagues.map((v) => el("button", { type: "button", class: "chip", "data-f": v.flavor_id, "data-o": v.origine,
      title: "vague choisie sur la réalité seule (nombre de pays en forte hausse ou baisse), que le système l'ait vue ou non",
      onclick: () => { tmStop(); tmGo(v.flavor_id, v.origine, true); } },
      el("span", { class: "k" }, v.sens === "hausse" ? "↑" : "↓"), `${v.nom} · ${ymAt(v.origine, 0)}`)));
  $("#tm-f").addEventListener("change", (e) => { tmStop(); tmGo(e.target.value); });
  $("#tm-g").addEventListener("change", (e) => { tmStop(); tm.geo = e.target.value; tm.shown = false; tmRender(); });
  $("#tm-o").addEventListener("change", (e) => { tmStop(); tm.o = e.target.value; tm.shown = false; tmRender(); });
  $("#tm-reveal").addEventListener("click", () => { tmStop(); tmReveal(); });
  $("#tm-play").addEventListener("click", tmPlay);
  const v = tm.idx.vagues[0];
  $("#tm").hidden = false;
  await tmGo(v.flavor_id, v.origine, true);
}

// ------------------------------------------------------------------ cycle de vie (description mesurée, pas une prévision)
const ST_SYM = { d: "⇈", c: "↑", m: "=", r: "↗", x: "↓", ".": "·" };
const cy = { data: null, f: null, all: false };
const CY_TILES = { CA: [2, 1], GB: [5, 1], DE: [6, 1], KR: [9, 1], JP: [10, 1], US: [2, 2], FR: [5, 2], CH: [6, 2],
  IT: [7, 2], IN: [8, 2], TH: [9, 2], MX: [2, 3], ES: [5, 3], BR: [3, 4], WORLD: [6, 4], AU: [10, 4] };
const CY_SHORT = { GB: "R.-Uni", US: "É.-Unis", KR: "Corée", TH: "Thaïl.", CH: "Suisse", DE: "Allem.", WORLD: "Monde" };
const stName = (k) => (cy.data.etapes[k] || "pas assez de données");
const stTag = (k, txt) => el("span", { class: `st st-${k === "." ? "none" : k}` }, `${ST_SYM[k]} ${txt ?? stName(k)}`);
function cyGeos() {
  const order = ["WORLD", ...Object.values(state.meta.regions || {}).flatMap((r) => r.pays)];
  const have = Object.keys((cy.data.aromes[cy.f] || {}).codes || {});
  return [...order.filter((g) => have.includes(g)), ...have.filter((g) => !order.includes(g))];
}
function cyMap() {
  const codes = cy.data.aromes[cy.f].codes;
  $("#cy-map").replaceChildren(...Object.entries(CY_TILES).map(([g, [c, r]]) => {
    const k = codes[g] ? codes[g].slice(-1) : ".";
    return el("div", { class: `tile st-${k === "." ? "none" : k}`, style: `grid-column:${c};grid-row:${r}`,
                       title: `${tmGeoLabel(g)} : ${stName(k)}` },
      el("b", {}, CY_SHORT[g] || tmGeoLabel(g)), el("span", { class: "sym", "aria-hidden": "true" }, ST_SYM[k]),
      el("span", {}, k === "." ? "peu de données" : stName(k)));
  }));
  $("#cy-now").textContent = `(${ymAt(cy.data.fin, 0, true)})`;
}
function cyFrise() {
  const codes = cy.data.aromes[cy.f].codes, geos = cyGeos();
  const start = ymIndex(cy.data.debut, "2008-01"), len = Object.values(codes)[0].length, n = len - start;
  const W = Math.round(Math.max(320, Math.min(1100, $("#cy-frise").clientWidth || 900)));
  const LW = W < 560 ? 62 : 110, R = 8, RH = W < 560 ? 13 : 16, G = 3, T = 4, B = 24;
  const H = T + geos.length * (RH + G) + B;
  const x = (i) => LW + ((i - start) / n) * (W - LW - R);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `Étapes du cycle de vie de ${cy.data.aromes[cy.f].nom} par pays depuis 2008` });
  geos.forEach((g, r) => {
    const y = T + r * (RH + G), c = codes[g];
    const lab = s("text", { x: LW - 6, y: y + RH - 4, "text-anchor": "end", "font-size": 11, fill: "var(--text-2)" });
    lab.textContent = W < 560 ? (CY_SHORT[g] || tmGeoLabel(g)) : tmGeoLabel(g); svg.append(lab);
    let i = start;
    while (i < len) {
      let j = i;
      while (j + 1 < len && c[j + 1] === c[i]) j++;
      const k = c[i];
      svg.append(s("rect", { x: x(i), y, width: Math.max(1, x(j + 1) - x(i) - (j + 1 < len ? 1 : 0)), height: RH, rx: 2,
                             fill: k === "." ? "var(--st-none)" : `var(--st-${k})` }));
      i = j + 1;
    }
  });
  const [y0] = ymParts(cy.data.debut);
  for (let i = start; i < len; i += 12) {
    const yr = y0 + Math.floor(i / 12);
    if ((yr % (W < 560 ? 4 : 2)) !== 0) continue;
    const t = s("text", { x: x(i), y: H - 8, "text-anchor": "middle", "font-size": 11, fill: "var(--text-3)" });
    t.textContent = yr; svg.append(t);
  }
  const cross = s("line", { y1: T, y2: H - B, stroke: "var(--text)", "stroke-width": 1, visibility: "hidden" });
  const hit = s("rect", { x: LW, y: T, width: W - LW - R, height: H - T - B, fill: "transparent" });
  svg.append(cross, hit);
  const tip = $("#tip");
  const move = (ev) => {
    const box = svg.getBoundingClientRect();
    const px = (ev.clientX - box.left) * (W / box.width), py = (ev.clientY - box.top) * (H / box.height);
    const i = Math.max(start, Math.min(len - 1, Math.floor(start + ((px - LW) / (W - LW - R)) * n)));
    const r = Math.max(0, Math.min(geos.length - 1, Math.floor((py - T) / (RH + G))));
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(el("b", {}, `${tmGeoLabel(geos[r])} · ${ymAt(cy.data.debut, i)}`), el("br"), stName(codes[geos[r]][i]));
    tip.hidden = false;
    tip.style.left = `${Math.min(ev.clientX + 14, window.innerWidth - tip.offsetWidth - 8)}px`; tip.style.top = `${ev.clientY + 14}px`;
  };
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  $("#cy-frise").replaceChildren(svg);
}
function cyMatrix() {
  const geos = ["WORLD", ...Object.values(state.meta.regions || {}).flatMap((r) => r.pays)];
  const score = (a) => Object.entries(a.codes).filter(([g]) => g !== "WORLD")
    .reduce((t, [, c]) => t + ({ d: 3, c: 2, r: 1 }[c.slice(-1)] || 0), 0);
  const rows = Object.entries(cy.data.aromes).sort((a, b) => score(b[1]) - score(a[1]) || a[1].nom.localeCompare(b[1].nom, "fr"));
  const shown = cy.all ? rows : rows.slice(0, 15);
  if (!cy.all && !shown.some(([f]) => f === cy.f)) { const cur = rows.find(([f]) => f === cy.f); if (cur) shown.push(cur); }
  $("#cy-matrix").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", {}, "Arôme"), geos.map((g) => el("th", { class: "cell", title: tmGeoLabel(g) },
      g === "WORLD" ? "Monde" : g)))),
    el("tbody", {}, shown.map(([f, a]) => el("tr", { class: f === cy.f ? "here" : null, onclick: () => cySelect(f, true) },
      el("td", {}, el("button", { type: "button", class: "linkbtn" }, a.nom)),
      geos.map((g) => {
        const k = a.codes[g] ? a.codes[g].slice(-1) : ".";
        return el("td", { class: "cell", title: `${a.nom}, ${tmGeoLabel(g)} : ${stName(k)}` },
          el("span", { class: `st-${k === "." ? "none" : k}` }, ST_SYM[k]));
      })))));
  $("#cy-more").textContent = cy.all ? "Voir seulement les 15 premiers" : `Voir les ${rows.length} arômes`;
}
function cyRisk() {
  const p = cy.data.preuves, te = p.test_2019_2025, tr = p.mise_au_point_2008_2018;
  const order = ["d", "x", "r", "c", "m"];
  $("#cy-risk").replaceChildren(el("h3", {}, "Ce que l'étape vaut, mesuré"),
    el("div", { class: "table-scroll" }, el("table", { class: "table" },
      el("thead", {}, el("tr", {}, el("th", {}, "Étape"), el("th", { class: "num" }, "Chute > 20 % l'an suivant"),
        el("th", { class: "num" }, "Hausse l'an suivant"))),
      el("tbody", {}, order.map((k) => {
        const lab = cy.data.etapes[k], v = te[lab], w = tr[lab];
        return el("tr", {}, el("td", {}, stTag(k)),
          el("td", { class: "num" }, share(v.chute_20), el("div", { class: "cell-sub" }, `2008-2018 : ${share(w.chute_20)}`)),
          el("td", { class: "num" }, share(v.hausse_an_suivant)));
      }), el("tr", {}, el("td", {}, "tous"), el("td", { class: "num" }, share(te.tous.chute_20)),
        el("td", { class: "num" }, share(te.tous.hausse_an_suivant)))))),
    el("p", { class: "note" }, `Test unique 2019-2025 (${te.tous.cas.toLocaleString("fr-FR")} cas, pays seulement), règles fixées `
      + "avant, sur 2008-2018. Ligne grise sous chaque chiffre : la même mesure sur 2008-2018."));
}
function cySelect(f, scroll) {
  if (!cy.data || !cy.data.aromes[f]) return;
  cy.f = f; $("#cy-f").value = f;
  cyMap(); cyFrise(); cyMatrix();
  if (scroll) $("#cy").scrollIntoView({ behavior: reduced() ? "auto" : "smooth", block: "start" });
}
async function initCycle() {
  cy.data = await getJSON("data/cycle.json");
  const te = cy.data.preuves.test_2019_2025, E = cy.data.etapes;
  const ups = ["d", "c", "m", "r", "x"].map((k) => te[E[k]].hausse_an_suivant);
  $("#cy-lead").textContent = "Chaque arôme, dans chaque pays, rangé en cinq étapes selon ses recherches des 3 dernières "
    + "années. C'est une description, pas une prévision : sur le test 2019-2025, l'étape dit peu de la direction de "
    + `l'année suivante (${share(Math.min(...ups))} à ${share(Math.max(...ups))} de hausses selon l'étape, `
    + `${share(te.tous.hausse_an_suivant)} en moyenne). Elle dit en revanche le risque : un arôme en décollage chute de `
    + `plus de 20 % l'année suivante dans ${share(te[E.d].chute_20)} des cas, contre ${share(te[E.m].chute_20)} pour un `
    + "arôme mature.";
  $("#cy-legend").replaceChildren(...["d", "c", "m", "r", "x"].map((k) => el("span", { title: cy.data.regles[E[k]] }, stTag(k))),
    el("span", { title: "volume de recherche trop faible dans la série Google, ou moins de 4 ans d'historique" }, stTag(".", "pas assez de données")));
  const names = Object.entries(cy.data.aromes).sort((a, b) => a[1].nom.localeCompare(b[1].nom, "fr"));
  $("#cy-f").replaceChildren(...names.map(([k, v]) => el("option", { value: k }, v.nom)));
  $("#cy-f").addEventListener("change", (e) => cySelect(e.target.value));
  $("#cy-more").addEventListener("click", () => { cy.all = !cy.all; cyMatrix(); });
  cyRisk();
  $("#cy").hidden = false;
  cySelect(state.current && cy.data.aromes[state.current.flavor_id] ? state.current.flavor_id : "matcha");
}

// ------------------------------------------------------------------ « Demandez à FlavorTrends » (IA locale, faits cités)
const ask = { api: new URLSearchParams(location.search).get("api") || "http://127.0.0.1:8000", live: false, model: null,
              examples: [], busy: false };
async function askHealth() {             // l'API interroge Ollama : laisser le temps (Windows peut ajouter ~2 s)
  const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 10000);
  if (!ask.live) $("#ask-status").textContent = "Recherche de l'assistant en direct sur cet ordinateur…";
  try {
    const r = await fetch(`${ask.api}/api/v2/ai/health`, { signal: ctl.signal });
    const h = await r.json();
    ask.live = !!(r.ok && h.reachable && h.model_installed); ask.model = h.model;
    if (ask.live) fetch(`${ask.api}/api/v2/ai/warmup`, { method: "POST" }).catch(() => {});   // modèle chargé avant la 1re question
  } catch (e) { ask.live = false; }
  clearTimeout(t);
  $("#ask-status").textContent = ask.live
    ? `Assistant en direct : IA locale ${ask.model}. Réponse immédiate, puis version rédigée par l'IA en 10 à 25 secondes.`
    : "Assistant en direct indisponible ici (il demande l'API locale « flavortrends serve » et Ollama). Les "
      + "questions d'exemple montrent des réponses déjà rédigées par l'IA locale, avec les mêmes contrôles.";
}
// Réponse de l'API v2 (clés anglaises, ID entiers) → forme des exemples statiques (slugs), que askRender affiche
function askFromV2(r) {
  const it = r.interpretation || {};
  return { question: r.question, reponse: r.answer, sources: r.sources, model: r.model, probleme: r.problem,
    generated_by: r.generated_by === "computed" ? "calcul" : r.generated_by,
    interpretation: { aromes: (it.flavors || []).map((f) => f.flavor_slug), pays: it.geos || [], region: it.region,
      segment: it.segment, intention: it.intent === "risk" ? "risque" : "opportunite" },
    faits: (r.facts || []).map((f) => ({ id: f.id, texte: f.text, flavor_id: f.flavor_slug, geo: f.geo })) };
}
function askText(txt, cited) {           // [F2] -> renvoi cliquable vers le fait
  const out = [];
  let last = 0;
  for (const m of txt.matchAll(/\[\s*F\s*(\d+)\s*\]/gi)) {
    out.push(txt.slice(last, m.index));
    out.push(el("a", { class: "cite", href: `#ask-f${m[1]}` }, `F${m[1]}`));
    cited.add(+m[1]); last = m.index + m[0].length;
  }
  out.push(txt.slice(last));
  return out;
}
function askRender(r, pre, extra) {
  const cited = new Set(r.sources || []);
  const body = askText(r.reponse, cited);
  const it = r.interpretation || {};
  const understood = [
    (it.aromes || []).length ? `arômes : ${it.aromes.map((f) => (state.aromes && state.aromes[f] && state.aromes[f].nom) || f).join(", ")}` : null,
    (it.pays || []).length ? `pays : ${it.pays.map(tmGeoLabel).join(", ")}` : null,
    it.region ? `région : ${(state.meta.regions[it.region] || {}).libelle || it.region}` : null,
    it.segment ? `marché : ${(state.meta.segments || {})[it.segment] || it.segment}` : null,
    it.intention === "risque" ? "intention : risques" : null].filter(Boolean);
  const badge = r.generated_by === "llm"
    ? el("span", { class: "badge strong" }, `Rédigé par l'IA locale ${r.model} · contrôlé`)
    : el("span", { class: "badge" }, "Réponse calculée, sans IA");
  const why = r.generated_by !== "llm" && r.probleme ? `L'IA a été écartée : ${r.probleme}.` : null;
  $("#ask-answer").replaceChildren(el("div", { class: "ask-card" },
    el("p", { class: "ask-q" }, `« ${r.question} »`),
    el("div", { class: "ask-meta" }, badge, pre ? el("span", { class: "muted small" }, "réponse d'exemple pré-calculée") : null,
      el("span", { class: "muted small" }, understood.length ? `Compris : ${understood.join(" · ")}` : "Rien de précis repéré : vue d'ensemble")),
    el("p", { class: "ask-text" }, ...body),
    extra || null,
    why ? el("p", { class: "note" }, why) : null,
    el("h3", {}, "Les faits utilisés ", el("span", { class: "muted small" }, "calculés par le projet, jamais par l'IA")),
    el("ol", { class: "ask-facts" }, (r.faits || []).map((f) => el("li", { id: `ask-f${f.id}`, class: cited.has(f.id) ? "used" : null },
      el("span", { class: "fid" }, `F${f.id}`), el("span", {}, f.texte),
      f.flavor_id && f.geo ? el("button", { type: "button", class: "linkbtn", onclick: () => askOpen(f.geo, f.flavor_id) }, "voir la fiche") : null)))));
}
async function askOpen(geo, fid) {
  if (state.meta.pays.some((p) => p.code === geo)) await loadGeo(geo, fid);
  $("#detail").scrollIntoView({ behavior: reduced() ? "auto" : "smooth", block: "start" });
}
async function askSubmit(q) {
  q = (q || "").trim();
  if (q.length < 3 || ask.busy) return;
  $("#ask-q").value = q;
  const ex = ask.examples.find((e) => e.question.toLowerCase() === q.toLowerCase());
  if (ex) { askRender(ex, true); return; }  // exemple déjà rédigé et contrôlé : instantané
  if (!ask.live) await askHealth();          // l'API a pu démarrer après la page : on revérifie avant de renoncer
  if (!ask.live) {
    $("#ask-answer").replaceChildren(el("p", { class: "note" }, "L'assistant en direct n'est pas joignable : lancez "
      + "« flavortrends serve » et Ollama sur cet ordinateur, puis réessayez. En attendant, essayez une question d'exemple."));
    return;
  }
  ask.busy = true; $("#ask-go").disabled = true;
  const t0 = Date.now();
  const post = (llm) => fetch(`${ask.api}/api/v2/ask`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: q, use_llm: llm }) }).then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
    .then(askFromV2);
  const pending = el("p", { class: "ask-pending" }, "L'IA locale rédige une version plus naturelle… 0 s");
  const tick = setInterval(() => {
    pending.textContent = `L'IA locale rédige une version plus naturelle… ${Math.round((Date.now() - t0) / 1000)} s`;
  }, 1000);
  try {
    askRender(await post(false), false, pending);   // 1) immédiat : les faits et une réponse calculée
    const full = await post(true);                    // 2) la version rédigée par l'IA, une fois contrôlée
    if (full.generated_by === "llm") askRender(full, false);
    else {
      pending.className = "note";
      pending.textContent = "L'IA n'a pas produit de version validée à temps : la réponse calculée reste affichée"
        + (full.probleme ? ` (${full.probleme}).` : ".");
    }
  } catch (e) {
    $("#ask-answer").replaceChildren(el("p", { class: "note" }, `L'assistant n'a pas répondu (${e.message}).`));
  } finally {
    clearInterval(tick); ask.busy = false; $("#ask-go").disabled = false;
  }
}
async function initAsk() {
  ask.examples = state.meta.assistant_exemples ? await getJSON("data/assistant_exemples.json").catch(() => []) : [];
  $("#ask-examples").replaceChildren(el("span", { class: "muted small", style: "align-self:center" }, "Exemples :"),
    ...ask.examples.map((e) => el("button", { type: "button", class: "chip", onclick: () => askSubmit(e.question) }, e.question)));
  $("#ask-form").addEventListener("submit", (ev) => { ev.preventDefault(); askSubmit($("#ask-q").value); });
  $("#ask").hidden = false;
  await askHealth();
  if (ask.examples.length) askRender(ask.examples[0], true);
}

// ------------------------------------------------------------------ calendrier des arômes (saison mesurée)
const ca = { data: null, geo: "WORLD", f: null };
function hexRgb(h) { h = h.trim().replace("#", ""); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)); }
function caColor(idx) {                 // divergente : bleu sous le mois moyen, gris au milieu, rouge au-dessus
  const cs = getComputedStyle(document.documentElement);
  const neg = hexRgb(cs.getPropertyValue("--div-neg")), mid = hexRgb(cs.getPropertyValue("--div-mid")),
        pos = hexRgb(cs.getPropertyValue("--div-pos"));
  const t = Math.max(-1, Math.min(1, Math.log2(Math.max(idx, 1) / 100) / 1.3));
  const end = t < 0 ? neg : pos, k = Math.abs(t);
  const rgb = mid.map((m, i) => Math.round(m + (end[i] - m) * k));
  const lum = rgb.map((c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  const L = 0.2126 * lum[0] + 0.7152 * lum[1] + 0.0722 * lum[2];
  return { bg: `rgb(${rgb.join(",")})`, fg: L > 0.33 ? "#0b0b0b" : "#ffffff" };
}
const caRows = () => Object.entries(ca.data.aromes)
  .filter(([f, a]) => a.pays[ca.geo] && (!$("#ca-only").checked || a.pays[ca.geo].classe !== "peu saisonnier"))
  .filter(([f]) => !state.segment || !state.aromes || !state.aromes[f] || inSegment(state.aromes[f].segment))
  .sort((x, y) => x[1].pays[ca.geo].pic - y[1].pays[ca.geo].pic
    || Math.max(...y[1].pays[ca.geo].profil) - Math.max(...x[1].pays[ca.geo].profil));
function caTable() {
  const rows = caRows();
  if (!rows.some(([f]) => f === ca.f)) {         // par défaut : la saison la plus marquée du pays
    const amp = ([, a]) => Math.max(...a.pays[ca.geo].profil) / Math.max(1, Math.min(...a.pays[ca.geo].profil));
    ca.f = rows.length ? rows.reduce((m, r) => (amp(r) > amp(m) ? r : m))[0] : null;
  }
  $("#ca-table").replaceChildren(
    el("thead", {}, el("tr", {}, el("th", {}, "Arôme"), MONTHS.map((m) => el("th", { class: "cell" }, m.replace(".", ""))))),
    el("tbody", {}, rows.map(([f, a]) => {
      const x = a.pays[ca.geo];
      return el("tr", { class: f === ca.f ? "here" : null, onclick: () => { ca.f = f; caTable(); caZoom(); } },
        el("td", {}, el("button", { type: "button", class: "linkbtn" }, a.nom),
          el("div", { class: "cell-sub" }, `${x.classe} · pic en ${MONTHS_LONG[x.pic - 1]}`)),
        x.profil.map((v, i) => {
          const c = caColor(v);
          return el("td", { class: `cell${i + 1 === x.pic ? " peak" : ""}`, style: `background:${c.bg};color:${c.fg}`,
                            title: `${a.nom}, ${MONTHS_LONG[i]} : ${v} (100 = mois moyen)` }, v);
        }));
    })));
  if (!rows.length) $("#ca-table").append(el("tbody", {}, el("tr", {}, el("td", { colspan: 13 }, "Aucun arôme pour ce filtre."))));
}
function caZoom() {
  const a = ca.f && ca.data.aromes[ca.f], x = a && a.pays[ca.geo];
  if (!x) { $("#ca-zoom").replaceChildren(); $("#ca-zoom-title").textContent = ""; $("#ca-zoom-text").textContent = ""; return; }
  $("#ca-zoom-title").textContent = `${a.nom} (${tmGeoLabel(ca.geo)})`;
  const W = Math.round(Math.max(300, Math.min(640, $("#ca-zoom").clientWidth || 600))), H = 220, L = 34, R = 8, T = 12, B = 26;
  const hi = Math.max(130, ...x.profil) * 1.08, bw = (W - L - R) / 12;
  const y = (v) => T + (1 - v / hi) * (H - T - B);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `Profil saisonnier de ${a.nom} (${tmGeoLabel(ca.geo)}) : pic en ${MONTHS_LONG[x.pic - 1]}` });
  for (const t of niceTicks(0, hi)) {
    svg.append(s("line", { x1: L, x2: W - R, y1: y(t), y2: y(t), stroke: "var(--grid)" }));
    const lab = s("text", { x: L - 5, y: y(t) + 4, "text-anchor": "end", "font-size": 11, fill: "var(--text-3)" });
    lab.textContent = t; svg.append(lab);
  }
  x.profil.forEach((v, i) => {
    const c = caColor(v), bx = L + i * bw + 2;
    const bar = s("rect", { x: bx, y: y(v), width: bw - 4, height: y(0) - y(v), rx: 3, fill: c.bg });
    const tip = s("title"); tip.textContent = `${MONTHS_LONG[i]} : ${v}`; bar.append(tip); svg.append(bar);
    const lab = s("text", { x: bx + (bw - 4) / 2, y: H - 9, "text-anchor": "middle", "font-size": 11,
                            fill: i + 1 === x.pic ? "var(--text)" : "var(--text-3)", "font-weight": i + 1 === x.pic ? 700 : 400 });
    lab.textContent = MONTHS[i].replace(".", "").slice(0, W < 420 ? 1 : 4); svg.append(lab);
  });
  svg.append(s("line", { x1: L, x2: W - R, y1: y(100), y2: y(100), stroke: "var(--text-2)", "stroke-dasharray": "4 3" }));
  const ml = s("text", { x: W - R, y: y(100) - 4, "text-anchor": "end", "font-size": 11, fill: "var(--text-2)" });
  ml.textContent = "mois moyen = 100"; svg.append(ml);
  $("#ca-zoom").replaceChildren(svg);
  const fin = (() => { let k = x.pic - 1; for (let n = 0; n < 11 && x.profil[(k + 1) % 12] > 100; n++) k = (k + 1) % 12; return k; })();
  const p = ca.data.preuves[x.classe];
  $("#ca-zoom-text").replaceChildren(
    `Recherches au-dessus du mois moyen de ${MONTHS_LONG[x.debut_hausse - 1]} à ${MONTHS_LONG[fin]}, pic en `,
    el("b", {}, MONTHS_LONG[x.pic - 1]), ` (${x.profil[x.pic - 1]}, contre ${x.profil[x.creux - 1]} au creux, en ${MONTHS_LONG[x.creux - 1]}). `,
    `Classé « ${x.classe} » sur ${x.annees} années (${ca.data.periode}). `,
    p && p.pic_a_un_mois !== null ? `Pour cette classe, le mois de pic appris avant 2019 est retombé à un mois près ${share(p.pic_a_un_mois)} des années 2019-2025 (25 % au hasard).` : "");
}
function caProof() {
  const p = ca.data.preuves;
  $("#ca-proof").replaceChildren(el("h3", {}, "Ce que vaut le calendrier, mesuré"),
    el("div", { class: "table-scroll" }, el("table", { class: "table" },
      el("thead", {}, el("tr", {}, el("th", {}, "Classe"), el("th", { class: "num" }, "Pic à un mois près"),
        el("th", { class: "num" }, "Pic exact"))),
      el("tbody", {}, ["très saisonnier", "saisonnier", "peu saisonnier"].map((c) => el("tr", {},
        el("td", { title: ca.data.regles[c] }, c), el("td", { class: "num" }, share(p[c].pic_a_un_mois)),
        el("td", { class: "num" }, share(p[c].pic_exact)))),
        el("tr", {}, el("td", {}, "au hasard"), el("td", { class: "num" }, share(p.hasard.un_mois)),
          el("td", { class: "num" }, share(p.hasard.exact)))))),
    el("p", { class: "note" }, `Profil et classe appris sur 2010-2018, puis vérifiés sur chaque année 2019-2025 `
      + `(${p.annees_test.toLocaleString("fr-FR")} années, pays seulement). Le calendrier affiché est appris sur ${ca.data.periode}.`));
}
function caRender() { caTable(); caZoom(); }
async function initCalendar() {
  ca.data = await getJSON("data/calendrier.json");
  const p = ca.data.preuves["très saisonnier"];
  $("#ca-lead").textContent = "Le mois de l'année où les recherches de chaque arôme culminent, pays par pays, tendance "
    + "de fond retirée. C'est le signal le plus fiable du projet : pour un arôme très saisonnier, le mois de pic appris "
    + `avant 2019 est retombé à un mois près ${share(p.pic_a_un_mois)} des années suivantes (25 % au hasard).`;
  const geos = ["WORLD", ...Object.values(state.meta.regions || {}).flatMap((r) => r.pays)];
  $("#ca-geo").replaceChildren(...geos.map((g) => el("option", { value: g }, tmGeoLabel(g))));
  $("#ca-geo").addEventListener("change", (e) => { ca.geo = e.target.value; caRender(); });
  $("#ca-only").addEventListener("change", caRender);
  $("#segment").addEventListener("change", () => { if (ca.data) caRender(); });
  $("#ca-scale").replaceChildren("sous le mois moyen ", ...[40, 70, 100, 150, 250].map((v) => {
    const c = caColor(v); return el("span", { class: "ca-sw", style: `background:${c.bg};color:${c.fg}` }, v);
  }), " au-dessus");
  caProof();
  $("#ca").hidden = false;
  caRender();
}

// ------------------------------------------------------------------ navigation (#PAYS/arome)
function select(flavorId, push) {
  state.current = state.cards.find((c) => c.flavor_id === flavorId) || state.cards[0] || null;
  if (push && state.current) history.replaceState(null, "", `#${state.geo}/${state.current.flavor_id}`);
  renderList(); renderDetail();
  if (cy.data && state.current) cySelect(state.current.flavor_id, false);
}
async function loadGeo(geo, flavorId) {
  state.geo = geo; $("#geo").value = geo;
  state.cards = await getJSON(`data/${geo}.json`);
  renderMonth();
  select(flavorId || (state.current && state.current.flavor_id) || (state.cards.find((c) => c.flavor_id === "matcha") || {}).flavor_id, true);
}
async function init() {
  try {
    state.meta = await getJSON("data/meta.json");
    state.radar = await getJSON("data/radar.json");
  } catch (e) {
    $("#detail").replaceChildren(el("p", {}, "Données introuvables. Lancez « flavortrends observatoire » puis servez ce dossier."));
    return;
  }
  $("#data-date").textContent = state.meta.donnees_jusqu_a;
  $("#geo").replaceChildren(...state.meta.pays.map((p) => el("option", { value: p.code }, `${p.label} (${p.aromes} arômes)`)));
  $("#segment").append(...Object.entries(state.meta.segments || {}).map(([k, v]) => el("option", { value: k }, v)));
  $("#segment").addEventListener("change", (e) => { state.segment = e.target.value; renderMonth(); renderList(); });
  renderKpis(); renderRadar();
  if (state.meta.machine) initMachine().catch(() => {});
  if (state.meta.cycle) initCycle().catch(() => {});
  if (state.meta.calendrier) initCalendar().catch(() => {});
  initAsk().catch(() => {});
  if ((state.meta.etudes || []).includes("matcha")) getJSON("data/etude_matcha.json").then(renderCase).catch(() => {});
  $("#geo").addEventListener("change", (e) => loadGeo(e.target.value));
  $("#search").addEventListener("input", renderList);
  $("#sure-only").addEventListener("change", renderList);
  $("#csv").addEventListener("click", downloadCsv);
  getJSON("data/aromes.json").then((a) => { state.aromes = a; renderDetail(); }).catch(() => {});
  const [g, f] = decodeURIComponent(location.hash.slice(1)).split("/");
  await loadGeo(state.meta.pays.some((p) => p.code === g) ? g : "WORLD", f);
}
let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { renderDetail(); if (tm.data) tmChart(); if (cy.data) cyFrise(); if (ca.data) caZoom(); }, 150);
});
init();
