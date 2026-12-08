# Norish für Home Assistant

Bindet eine selbst gehostete [Norish](https://norish.dev)-Instanz in Home Assistant ein.

## Was kommt rein

| Entität | Inhalt |
|---|---|
| `todo.norish_einkaufsliste` | Norish-Einkaufsliste: hinzufügen, abhaken, löschen, auch per Sprache (Assist). Zutaten aus Rezepten tragen eine Notiz wie „für Lasagne (Do)“. |
| `calendar.norish_essensplan` | Essensplan als Kalender |
| `sensor.norish_heute` / `sensor.norish_morgen` | Hauptgericht des Tages, alle Mahlzeiten als Attribute |
| `image.norish_heute_bild` / `image.norish_morgen_bild` | Bild des Gerichts |
| `sensor.norish_offene_einkaufe` | Anzahl offener Einträge |

Aktionen: `norish.import_recipe` (Rezept per Link importieren), `norish.plan_meal` (Rezept oder Notiz einplanen).

## Installation

1. HACS → ⋮ → Benutzerdefinierte Repositories → `https://github.com/tanke0815/ha-norish`, Typ „Integration“.
2. „Norish“ herunterladen, Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → Integration hinzufügen → Norish. Adresse und API-Schlüssel eingeben.

Abfrage: Einkaufsliste jede Minute, Essensplan alle 10 Minuten (Norish erlaubt 500 Abfragen pro Stunde und Schlüssel).
