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
