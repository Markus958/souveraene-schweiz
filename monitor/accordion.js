function sectionStatus(kind, items) {
  const list = Array.isArray(items) ? items : [];
  if (kind === 'news') {
    return list.length
      ? {text:`${list.length} Artikel mit Post-Potenzial`, action:true}
      : {text:'Keine relevanten News', action:false};
  }
  if (kind === 'eu') {
    const changed = list.filter(item => item.status === 'changed').length;
    const unclear = list.filter(item => !['changed','unchanged','baseline'].includes(String(item.status || ''))).length;
    if (changed) return {text:`${changed} Änderung${changed === 1 ? '' : 'en'} – prüfen`, action:true};
    if (unclear) return {text:`${unclear} unklarer Verfahrensstand – prüfen`, action:true};
    return {text:list.length ? 'Keine Änderung' : 'Keine EU-Verfahrenseinträge', action:false};
  }
  if (kind === 'risks') {
    const mediaHints = list.filter(item => item.media_hint === true).length;
    const changes = list.filter(item => item.change_recommended === 'Ja').length;
    const incomplete = list.filter(item => item.source_check_complete === false).length;
    if (changes) return {text:`${changes} Websiteänderung${changes === 1 ? '' : 'en'} empfohlen`, action:true};
    if (mediaHints) return {text:`${mediaHints} Medienhinweis${mediaHints === 1 ? '' : 'e'} – prüfen`, action:true};
    if (incomplete) return {text:`${incomplete} Dossier${incomplete === 1 ? '' : 's'} mit unvollständiger Quellenlage – prüfen`, action:true};
    return {text:list.length ? 'Keine Websiteänderung empfohlen' : 'Keine Risiko-Dossiers', action:false};
  }
  return {text:'', action:false};
}

function renderMonitorSection(title, kind, items, bodyHtml, statusOverride = null) {
  const status = statusOverride || sectionStatus(kind, items);
  const cls = status.action ? 'section-action' : 'section-clear';
  return `<details class="monitor-section ${cls} monitor-section-${kind}">
    <summary><span class="section-title">${esc(title)}</span><span class="section-status">${esc(status.text)}</span></summary>
    <div class="section-body">${bodyHtml}</div>
  </details>`;
}

const RISK_TOPIC_LABELS = {
  f35: 'F-35 / Air2030',
  patriot: 'Patriot / Bodluv GR',
  ubs: 'UBS',
  ahv13: '13. AHV-Rente',
  ahv: '13. AHV-Rente',
};

function riskMediaHints(report) {
  const pool = Array.isArray(report.news) ? report.news : [];
  const hints = [];
  const seen = new Set();
  const filters = typeof currentFilters === 'function' ? currentFilters() : {term:'',status:'all',dossier:'all'};

  for (const item of pool) {
    const dossiers = Array.isArray(item.risk_dossiers) ? item.risk_dossiers : [];
    for (const rawId of dossiers) {
      const id = String(rawId || '').trim();
      if (!id) continue;
      const topic = RISK_TOPIC_LABELS[id] || id;
      const key = `${id}|${item.event_id || item.headline || ''}`;
      if (seen.has(key)) continue;
      if (filters.dossier !== 'all' && filters.dossier !== topic) continue;
      if (filters.status !== 'all' && filters.status !== 'Unklar' && filters.status !== 'Neu') continue;
      if (filters.term && !matchesSearch([topic,item.headline,item.summary,item.why_important], filters.term)) continue;
      seen.add(key);
      hints.push({
        date: item.date,
        topic,
        status: 'Medienhinweis',
        news: [item.headline || item.summary || 'Neue Meldung zum Dossier'],
        news_text: `Medienhinweis: ${item.headline || item.summary || 'Neue Meldung zum Dossier'}. Primärquelle prüfen.`,
        change_recommended: 'Offen',
        source_check_complete: true,
        media_hint: true,
        source: item.source || null,
      });
    }
  }
  return hints;
}

function renderRiskItems(items) {
  if (!items.length) return '<div class="empty">Keine neue Entwicklung in den Risiko-Dossiers in diesem Lauf.</div>';
  return `<div class="table-wrap"><table class="risk-table">
    <thead><tr><th class="c-dossier">Dossier</th><th class="c-news">Neuigkeit</th><th class="c-change">Websiteänderung</th></tr></thead>
    <tbody>${items.map(item => `<tr>
      <td><strong>${esc(item.topic || '-')}</strong>${item.media_hint ? '<div class="small">Medienhinweis</div>' : ''}</td>
      <td>${esc(item.news_text || '-')}</td>
      <td>${item.media_hint ? '<span class="yes">Primärquelle prüfen</span>' : `<span class="${item.change_recommended === 'Ja' ? 'yes' : 'no'}">${esc(item.change_recommended || '-')}</span>`}</td>
    </tr>`).join('')}</tbody>
  </table></div>`;
}

function renderNewsGroups(report, newItems, filteredCatchup) {
  const earlier = earlierCurrentNews(report, newItems, 10);
  const newCount = Array.isArray(newItems) ? newItems.length : 0;
  const parts = [];
  parts.push(`<div class="news-group-title">Neue Meldungen <span>${newCount}</span></div>`);
  parts.push(newCount ? renderNews(newItems) : '<div class="empty">Keine neuen Meldungen seit dem letzten vollständigen Lauf.</div>');
  if (earlier.length) {
    parts.push(`<div class="news-group-title news-group-earlier">Weitere aktuelle Meldungen <span>${earlier.length}</span><small>bereits früher erfasst</small></div>`);
    parts.push(renderNews(earlier));
  }
  const catchup = Array.isArray(filteredCatchup) ? filteredCatchup : filterNewsList((report.news_catchup || []).map(item => ({...item, status:"Nachtrag"})));
  if (catchup.length) {
    parts.push(`<div class="news-group-title news-group-earlier">Nachträge aus amtlichen Quellen <span>${catchup.length}</span><small>Originalpublikation vor heute</small></div>`);
    parts.push(`<div class="table-wrap"><table class="risk-table"><thead><tr><th class="c-dossier">Originalpublikation / Quelle</th><th class="c-news">Meldung</th><th class="c-change">Datum</th></tr></thead><tbody>${catchup.map(item => `<tr><td><a class="article-link" href="${esc(item.source?.url || '#')}" target="_blank" rel="noopener noreferrer">${esc(sourceDisplay(item))}</a></td><td><strong>${esc(item.headline)}</strong><div>${esc(item.summary || '-')}</div></td><td>${esc(item.published_date || '-')}</td></tr>`).join('')}</tbody></table></div>`);
  }
  return {html:parts.join(''), earlier, catchup};
}

const renderSnapshotBase = renderSnapshot;
renderSnapshot = function(report, filtered = null) {
  const data = filtered || {news: newsPool(report), procedures: report.procedures || [], risks: report.risks || []};
  const hints = riskMediaHints(report);
  const risks = [...data.risks, ...hints];
  const newsGroups = renderNewsGroups(report, data.news, data.catchup);
  const totalNews = data.news.length + newsGroups.earlier.length + newsGroups.catchup.length;
  const firstQualified = newsGroups.earlier.filter(
    item => item.qualification_context === 'first_time_qualified'
  ).length;
  const previouslyQualified = newsGroups.earlier.length - firstQualified;
  const newsStatus = {
    text: (firstQualified
      ? `${data.news.length} neu · ${firstQualified} erstmals qualifiziert · ${previouslyQualified} früher erfasst`
      : data.news.length
        ? `${data.news.length} neu · ${newsGroups.earlier.length} früher erfasst`
        : `${newsGroups.earlier.length} aktuell · nichts neu`) + (newsGroups.catchup.length ? ` · ${newsGroups.catchup.length} Nachträge` : ""),
    // A qualified working-list candidate is actionable even if the strict
    // publication delta is empty. No candidate is relabelled as a new article.
    action: totalNews > 0,
  };
  return [
    renderMonitorSection('News mit Post-Potenzial', 'news', new Array(totalNews), newsGroups.html, newsStatus),
    renderMonitorSection('EU-Verfahren', 'eu', data.procedures, renderProcedures(data.procedures)),
    renderMonitorSection('Risiko-Dossiers', 'risks', risks, renderRiskItems(risks)),
  ].join('');
};

function keepMonitorTitleShort() {
  const title = document.getElementById('pageTitle');
  if (!title) return;
  const wanted = 'News-, EU- und Risikomonitor';
  if (title.textContent !== wanted) title.textContent = wanted;
  const observer = new MutationObserver(() => {
    if (title.textContent !== wanted) title.textContent = wanted;
  });
  observer.observe(title, {childList:true,characterData:true,subtree:true});
}

keepMonitorTitleShort();
if (Array.isArray(reports) && reports.length) renderAll();
