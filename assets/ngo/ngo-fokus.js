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
      if (!nodes.has(target)) nodes.set(target, {name: targetName, roles: []});
      const node = nodes.get(target);
      if (node.name !== targetName) throw new Error('Widersprüchliche Gegenstelle');
      const rolle = [...new Set([row.rolle, row.amt, row.klasse].filter(label))].join(' · ');
      node.roles.push((row.kind === 'historical' ? 'Früher' : 'Aktuell') + (rolle ? ': ' + rolle : ''));
    }
    return {name: focus.name, nodes: [...nodes.values()], abgeschnitten: body.abgeschnitten, limit: spec.limit, ohneGegenstelle};
  }

  if (typeof module === 'object' && module.exports) { module.exports = normalisiere; return; }
  const host = document.getElementById('ngoBegrenzterFokus');
  const params = new URLSearchParams(location.search), ref = params.get('ref'), typ = params.get('typ');
  if (!host || params.getAll('ref').length !== 1 || params.getAll('typ').length !== 1 ||
      !has(SPECS, typ) || !validRef(ref)) return;
  const status = host.querySelector('[role=status]'), title = host.querySelector('h2'), list = host.querySelector('ul');
  function element(tag, value) { const el = document.createElement(tag); if (value) el.textContent = value; return el; }
  host.hidden = false;
  status.textContent = 'Die begrenzte Einzelansicht wird geladen …';
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 10000);
  Promise.resolve().then(() => root.NgoApi({basis: host.dataset.apiBasis}).referenz(ref, typ, 'detail', {}, controller.signal))
    .then(body => {
      const data = normalisiere(body, typ, ref), fragment = document.createDocumentFragment();
      for (const item of data.nodes) {
        const row = element('li'), roles = element('ul');
        row.append(element('strong', item.name));
        for (const role of item.roles) roles.append(element('li', role));
        row.append(roles);
        fragment.append(row);
      }
      title.textContent = data.name;
      title.hidden = false;
      list.replaceChildren(fragment);
      list.hidden = !data.nodes.length;
      const kurz = typ === 'organisation' ? 'Jede Person erscheint einmal.' : 'Jede Organisation erscheint einmal.';
      status.textContent = (data.abgeschnitten ? 'Begrenzter Ausschnitt aus höchstens ' + data.limit + ' Beziehungen. ' : '') +
        (data.nodes.length ? 'Direkt erfasste Beziehungen. ' + kurz : 'Keine passenden Gegenstellen in dieser Ansicht.') +
        (data.ohneGegenstelle ? ' Verbindungen ohne zugeordnete Person werden hier nicht gezeigt.' : '');
    }).catch(error => {
      if (error.status === 401) {
        status.textContent = 'Für diese Detailansicht brauchst du eine persönliche Einladung. Öffne den Link aus deiner E-Mail.';
      } else if (error.status === 429) {
        status.textContent = 'Ein Abruflimit wurde erreicht. Bereits heute betrachtete Details zählen nicht erneut zum Tageslimit.';
      } else {
        status.textContent = 'Die begrenzte Einzelansicht ist nicht verfügbar. Bitte zurück zum Cockpit.';
      }
    }).finally(() => clearTimeout(timeout));
})(typeof window !== 'undefined' ? window : null);
