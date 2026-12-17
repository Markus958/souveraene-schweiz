(function (root) {
  'use strict';
  const REF = /^r1_[a-f0-9]{64}$/;
  const SPECS = {
    organisation: { limit: 30, ref: 'person_ref', name: 'person' },
    person: { limit: 40, ref: 'organisation_ref', name: 'organisation' }
  };
  const has = (o, key) => Object.prototype.hasOwnProperty.call(o, key);
  const label = value => typeof value === 'string' && value.trim();
  const validRef = value => typeof value === 'string' && REF.test(value);

  function normalisiere(body, typ, ref) {
    const spec = has(SPECS, typ) && SPECS[typ];
    const focus = spec && body && body[typ];
    if (!focus || body.typ !== typ || focus.ref !== ref || !label(focus.name) ||
        body.limit !== spec.limit || !Array.isArray(body.beziehungen) ||
        body.beziehungen.length > spec.limit || typeof body.abgeschnitten !== 'boolean') {
      throw new Error('Ungültige Detailantwort');
    }
    const nodes = new Map(), relationships = new Set();
    let ohneGegenstelle = 0;
    for (const row of body.beziehungen) {
      if (!row || !validRef(row.ref) || !['current', 'historical'].includes(row.kind)) {
        throw new Error('Ungültige Beziehung');
      }
      if (relationships.has(row.ref)) continue;
      relationships.add(row.ref);
      const target = row[spec.ref], targetName = row[spec.name];
      // Organisation-Organisation-Belege haben in dieser Einzelansicht keine Person.
      if (typ === 'organisation' && !label(targetName) && (target == null || validRef(target))) {
        ohneGegenstelle++;
        continue;
      }
      if (!validRef(target) || !label(targetName)) throw new Error('Ungültige Gegenstelle');
      if (!nodes.has(target)) nodes.set(target, {name: targetName, ref: target, roles: []});
      const node = nodes.get(target);
      if (node.name !== targetName) throw new Error('Widersprüchliche Gegenstelle');
      const rolle = [...new Set([row.rolle, row.amt, row.klasse].filter(label))].join(' · ');
      node.roles.push((row.kind === 'historical' ? 'Früher' : 'Aktuell') + (rolle ? ': ' + rolle : ''));
    }
    return {name: focus.name, nodes: [...nodes.values()], abgeschnitten: body.abgeschnitten, limit: spec.limit, ohneGegenstelle};
  }

  const MAX_FINANZ_ZEILEN = 40;
  const CHF = new Intl.NumberFormat('de-CH', { style: 'currency', currency: 'CHF' });

  function normalisiereFinanzierung(data) {
    if (!data || data.quelle !== 'IWP v2026.3' || !Array.isArray(data.zahlungen) ||
        data.zahlungen.length > MAX_FINANZ_ZEILEN || typeof data.abgeschnitten !== 'boolean') {
      throw new Error('Ungültige Finanzierungsantwort');
    }
    const seen = new Set();
    const zahlungen = data.zahlungen.map(row => {
      if (!row || ![2024, 2025].includes(row.jahr) || !label(row.zahlstelle) ||
          row.zahlstelle.length > 200 || typeof row.betrag_chf !== 'string' ||
          !/^\d{1,12}\.\d{2}$/.test(row.betrag_chf) || Number(row.betrag_chf) <= 0 ||
          !Number.isSafeInteger(row.anzahl) || row.anzahl < 1) {
        throw new Error('Ungültige Zahlungszeile');
      }
      const key = row.jahr + ':' + row.zahlstelle;
      if (seen.has(key)) throw new Error('Doppelte Jahresposition');
      seen.add(key);
      return { jahr: row.jahr, zahlstelle: row.zahlstelle, betrag: CHF.format(row.betrag_chf), anzahl: row.anzahl };
    });
    return { zahlungen, abgeschnitten: data.abgeschnitten };
  }

  function zeigeFinanzierung(host, payload) {
    const section = host.querySelector('[data-ngo-finanzierung]');
    if (!section) return;
    const info = section.querySelector('[data-finanz-status]');
    const table = section.querySelector('table');
    let data;
    try {
      data = normalisiereFinanzierung(payload);
    } catch (error) {
      info.textContent = 'Die Finanzierungsdaten sind derzeit nicht verfügbar.';
      section.hidden = false;
      return;
    }
    const rows = document.createDocumentFragment();
    for (const entry of data.zahlungen) {
      const row = element('tr');
      [String(entry.jahr), entry.zahlstelle, entry.betrag, String(entry.anzahl)].forEach(value => row.append(element('td', value)));
      rows.append(row);
    }
    table.querySelector('tbody').replaceChildren(rows);
    table.hidden = !data.zahlungen.length;
    info.textContent = data.zahlungen.length
      ? 'Erfasste IWP-Auszahlungen des Bundes 2024 und 2025, je Zahlstelle und Jahr. Die Erfassung ist nicht vollständig.' +
        (data.abgeschnitten ? ' Es werden höchstens 40 Zeilen angezeigt.' : '')
      : 'Im bisher erfassten IWP-Bestand sind für diese Organisation keine Auszahlungen für 2024 oder 2025 belegt. Das bedeutet nicht, dass sie keine öffentlichen Gelder erhielt.';
    section.hidden = false;
  }

  if (typeof module === 'object' && module.exports) { module.exports = normalisiere; module.exports.normalisiereFinanzierung = normalisiereFinanzierung; return; }
  const host = document.getElementById('ngoBegrenzterFokus');
  const params = new URLSearchParams(location.search), ref = params.get('ref'), typ = params.get('typ');
  if (!host || params.getAll('ref').length !== 1 || params.getAll('typ').length !== 1 ||
      !has(SPECS, typ) || !validRef(ref)) return;
  const status = host.querySelector('[role=status]'), title = host.querySelector('h2');
  const netz = document.getElementById('ngoFokusNetz'), list = netz.querySelector('[data-netz-knoten]');
  document.getElementById('ngoFokusStart').hidden = true;
  function element(tag, value) { const el = document.createElement(tag); if (value) el.textContent = value; return el; }
  host.hidden = false;
  status.textContent = 'Die begrenzte Einzelansicht wird geladen …';
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 10000);
  Promise.resolve().then(() => root.NgoApi({basis: host.dataset.apiBasis}).referenz(ref, typ, 'detail', {}, controller.signal))
    .then(body => {
      const data = normalisiere(body, typ, ref), fragment = document.createDocumentFragment();
      for (const item of data.nodes) {
        const row = element('li'), roles = element('ul');
        row.className = 'ngo-netz-knoten';
        const link = element('a', item.name);
        link.href = './?ref=' + encodeURIComponent(item.ref) + '&typ=' + (typ === 'organisation' ? 'person' : 'organisation');
        row.append(link);
        for (const role of item.roles) roles.append(element('li', role));
        row.append(roles);
        fragment.append(row);
      }
      if (typ === 'organisation' && has(body, 'finanzierung')) zeigeFinanzierung(host, body.finanzierung);
      title.textContent = data.name;
      title.hidden = false;
      list.replaceChildren(fragment);
      netz.querySelector('[data-netz-name]').textContent = data.name;
      netz.hidden = !data.nodes.length;
      const kurz = typ === 'organisation' ? 'Jede Person erscheint einmal.' : 'Jede Organisation erscheint einmal.';
      status.textContent = (data.abgeschnitten ? 'Begrenzter Ausschnitt aus höchstens ' + data.limit + ' Beziehungen. ' : '') +
        (data.nodes.length ? 'Direkt erfasste Beziehungen. ' + kurz : 'Keine passenden Gegenstellen in dieser Ansicht.') +
        (data.ohneGegenstelle ? ' Verbindungen ohne zugeordnete Person werden hier nicht gezeigt.' : '');
    }).catch(error => {
      if (error.status === 401) {
        status.textContent = 'Du bist in diesem Browser nicht für die Detailansicht angemeldet.';
        document.getElementById('ngoFokusAnmeldung').hidden = false;
      } else if (error.status === 429) {
        if (error.abruflimit === 'tageslimit') {
          status.textContent = 'Für deinen Zugang sind heute keine neuen Details verfügbar. Bereits heute betrachtete Details zählen nicht erneut zum Tageslimit.';
        } else if (error.abruflimit === 'kurz') {
          status.textContent = 'Der Abruf wurde vorübergehend gebremst. Warte kurz und versuche es erneut.';
        } else {
          status.textContent = 'Der Abruf wurde begrenzt. Bitte versuche es später erneut.';
        }
      } else {
        status.textContent = 'Die begrenzte Einzelansicht ist nicht verfügbar. Bitte zurück zum Cockpit.';
      }
    }).finally(() => clearTimeout(timeout));
})(typeof window !== 'undefined' ? window : null);
