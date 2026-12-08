# P0 NGO-Cockpit – Extraktionsschutz und Personendubletten

Stand: 08.12.2026, 09:42 Uhr (Europe/Zurich)

## Kurzfazit

Der produktive GitHub-Pages-Build veröffentlichte den vollständigen NGO-Bestand
als `assets/ngo/ngo-netzwerk.json` (5'958'067 Byte). Der aktuelle Hauptzweig und
das Pages-Artefakt enthalten diese Datei nicht mehr. Das Cockpit lädt nur noch
serverseitig begrenzte API-Antworten. Die bisherige, unbeschränkte
Netzwerkgrafik ist bis zu ihrer API-Anbindung deaktiviert.

## Ursache

- `ngo/index.html`, `ngo/cockpit.html`, `ngo-cockpit.js` und
  `ngo-netz-seite.js` luden den Vollbestand direkt im Browser.
- Der Pages-Build kopierte den Repository-Inhalt ohne NGO-Ausschluss.
- Daniel Jositsch liegt im geprüften Datenstand einmal mit der kanonischen ID
  `PERS:daniel_jositsch` vor. Seine 34 belegten aktuellen Beziehungen wurden
  über denselben Personenindex geführt. Mehrfachknoten waren damit ein
  Darstellungs-/Abfrageproblem, nicht ein zulässiger Namens-Merge.

## Änderungen

- Cockpit auf `private/v3/cockpit/*` und die begrenzten Suchendpunkte umgestellt.
- Suchtreffer werden zusätzlich anhand `Typ + Referenztoken` dedupliziert.
- Vollständige JSON-Datei aus dem aktuellen Hauptzweig entfernt.
- Build-Guard blockiert NGO-Vollbestand, Quelldateien, alte JSON-Zugriffe und
  Fallbacks im Pages-Artefakt.
- Alte browserseitige Vollbestands-Skripte werden nicht mehr publiziert.
- Unbeschränkte Netzwerkgrafik vorübergehend deaktiviert; Design und Cockpit-
  Filteroberfläche bleiben erhalten.

## Testergebnisse

- `node tests/ngo-cockpit-api.test.cjs`: bestanden.
- JavaScript-Syntaxprüfung beider API-Clients: bestanden.
- GitHub Pages Deployment `48021807252`: bestanden.
- Produktiver JSON-Pfad: HTTP 404.
- Aktueller Raw-GitHub-Pfad auf `main`: HTTP 404.
- Produktives Cockpit enthält API-Basis und nur API-Client-Skripte.
- Suche `Daniel Jositsch`: genau ein Treffer und ein kanonischer Referenztoken.
- Suche `Kurt Imhof Stiftung`: genau ein Organisationstreffer.
- Fremder Origin: HTTP 403.
- Ungültige Kurzsuche mit überhöhtem Limit: HTTP 400.
- Wiederholte/systematische Abfragen: HTTP 429 mit `Retry-After: 60` beobachtet.

## Verbleibende Risiken und Blocker

- Historische Git-Commits des öffentlichen Repositorys enthalten den früheren
  JSON-Vollbestand weiterhin und liefern HTTP 200. Ein Löschen aus `main`
  entfernt veröffentlichte Git-Historie, Forks, Klone und Caches nicht. Eine
  History-Rewrite-/Repository-Privacy-Entscheidung ist separat nötig.
- Der API-Server konnte mangels SSH-Berechtigung nicht im Quellcode oder auf
  Datenbankebene geprüft/geändert werden. Damit sind vollständige DB-Dubletten-
  Scans, Constraints, Knoten-/Kanten-/Tiefenlimits aller Endpunkte und
  kumulative Langzeitlimits noch nicht unabhängig verifiziert.
- Die Netzwerkgrafik bleibt absichtlich deaktiviert, bis ein begrenzter
  Graph-Endpunkt mit kanonischen Personen-IDs verfügbar und getestet ist.

## Empfohlene nächste Aktion

Serverzugriff bereitstellen und dort (1) kanonische Personen-ID-Constraints,
(2) kantenbezogene Eindeutigkeitsregeln ohne Namens-Automerges, (3) harte
Grenzen für Knoten, Kanten, Cluster, Tiefe und Pagination sowie (4) kumulative
Session-/IP-Limits prüfen. Danach die Netzwerkgrafik gegen diesen Endpunkt
reaktivieren und den Jositsch-Fall als produktiven End-to-End-Test festhalten.

