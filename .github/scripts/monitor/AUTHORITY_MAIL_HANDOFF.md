# Stündliches Behördenpostfach → Newsmonitor/Riskmonitor

Die verbundene ChatGPT-Aufgabe liest das Postfach ausschliesslich lesend. Sie schreibt
ausschliesslich verifizierte, bereits öffentlich zugängliche Behördenoriginale mit
eigener sachlicher Kurzfassung in `data/monitor/state/authority_mail.json` auf main.
Das Repository ist öffentlich: keine Mailtexte, Adressen, Nachrichten-IDs, Empfänger,
Trackinglinks oder Anhänge eintragen. Kein Schreiben an fertigen Monitorberichten.

Schema 1: `checked_at` und `last_successful_check_at` (UTC ISO-8601, letzterer null
bis zum ersten vollständigen Erfolg), `status` success/partial/failed, `revision`
(neue eindeutige Version nur bei neuen oder substantiell veränderten
Meldungen), `findings` (höchstens 200, neueste zuerst). Pro Meldung nur
url, title, summary, published_at, optional updated_at und source_id aus der
amtlichen Quellenregistrierung. Veröffentlichungstag darf YYYY-MM-DD sein;
niemals den Empfangszeitpunkt der Mail als Publikationsdatum ausgeben.
Original-URLs ohne Tracking oder Fragment; gemeinsame kanonische URL-Identität
und semantischer Abgleich vor der Übergabe.

Jeder Check aktualisiert den Status. Bei Teilausfall bleiben verifizierte Funde
nutzbar, der letzte erfolgreiche Prüfzeitpunkt wird nicht verschoben; nicht
abrufbare Quellen werden im überlappenden nächsten Lauf erneut geprüft.
Prüfe den Index der vorhandenen Berichte, nicht die blosse Existenz jedes
Kalendertages. Fehlende tatsächliche Vergleichsdaten verhindern eine Freigabe
nicht sicher abgleichbarer Kandidaten.

Ein Push der Übergabedatei aktiviert den normalen Daily-Workflow, der nur bei
nicht bereits im aktuellen Bericht verarbeiteter Meldungsrevision rechnet.
Der Daily-Workflow verwendet die neue Übergabe statt des alten Raspberry-Feeds,
wenn die Datei existiert. Ohne Übergabe bleibt der bestehende Opt-in-Pfad intakt.
Der Workflow verwendet dieselben News-/Risiko-/Quellen-/Dublettenfilter und dieselbe
Concurrency-Gruppe wie der manuelle Full Run. Keine direkte Veränderung der
Risikodossiers, keine Posts, kein separater Newsmonitor. Die 07:30-Ausführung
und der manuelle Full Run bleiben unverändert. Der Status wird erst mit einem
normalen Monitorlauf öffentlich im vorhandenen Qualitätsbereich aktualisiert.
Heartbeat-Pushes alleine lösen kein Pages-Deployment aus.
