# Bilateralis: neue Fragen freigeben

Der vollständige Redaktionspool bleibt ausserhalb dieses öffentlichen Repositorys.
In `bilateralis/Quiz/quiz_fragen.json` stehen nur bereits freigegebene Fragen.
Spielstände werden im Browser gespeichert; das Spiel benötigt keine Datenbank.

1. Den aktuellen privaten Fragenmaster lokal bereitstellen, ausserhalb des Repositorys.
2. Vom Repository-Stamm aus den Export erzeugen:

   ```sh
   python .github/scripts/bilateralis_release.py /pfad/zum/privaten-fragenmaster.json \
     --output bilateralis/Quiz/quiz_fragen.json
   python .github/scripts/bilateralis_release.py
   ```

3. Nur den Export prüfen und committen. Die Prüfung verwendet den Kalendertag in
   der Schweiz und läuft auch vor dem normalen Pages-Deployment. Es gibt keinen
   automatischen Import aus dem privaten Master.
4. Nach dem Deployment Quizseite und Fragen-JSON laden. Der private Fragenmaster
   darf weder eingecheckt noch im Website-Artefakt abgelegt werden.

Die Vorschau in den Spieleinstellungen zeigt nur Fragen aus einer im jeweiligen
Browser geladenen Testdatei. Sie veröffentlicht keine Fragen.

## Fragenpool v3.8

Die Formate Inhaltsfrage, Mythos/Fakt, Schätzfrage und echte Zuordnung werden
unterstützt. Der unveränderte redaktionelle Originalpool, die Freigabe-ID-Liste
und der daraus abgeleitete vollständige Fragenmaster bleiben privat.

Die Freigaben erfolgen in Tranchen. Die veröffentlichten Fragen können aus dem
privaten Fragenmaster mit dem oben beschriebenen Befehl fortgeschrieben werden.
Der Zeitplan veröffentlicht nicht von selbst. Bei einem neuen Zeitplan mit
dem unveränderten Originalpool erstellt `bilateralis_v38.py plan` einen
separaten, explizit datierten Freigabeplan; `bilateralis_v38.py prepare`
wandelt diesen privaten Plan und den Originalpool in den privaten Fragenmaster um.
Freigabetranchen werden deterministisch nach Dossier, Frageformat und
Schwierigkeitsgrad gemischt. Weder der Plan noch der Master gehört ins Repository.
