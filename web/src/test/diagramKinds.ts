// One diagram of each kind a Heinzel is told it can draw, in English and in German, as a Heinzel would write it.
const block = (text: string) => `\`\`\`mermaid\n${text}\n\`\`\``;
export const ENGLISH = {
  flowchart: `flowchart LR
  accTitle: How an invoice is paid
  accDescr: Small ones at once, large ones after a yes
  A[Invoice arrives] --> B{More than €500?}
  B -->|Yes| C[Ask first]
  B -->|No| D[Pay it]
  C --> D
  subgraph Office
    D --> E([Filed])
  end
  classDef mark fill:#ffef99,stroke:#c90
  class C mark`,
  sequence: `sequenceDiagram
  actor A as Ada
  participant H as Helga
  participant C as Calendar
  A->>H: Is Tuesday free?
  H->>C: Look at Tuesday
  C-->>H: Two meetings
  Note over A,H: Helga asks first
  alt Room at noon
    H-->>A: Yes, from 12:00
  else Full
    H-->>A: No, Wednesday then
  end`,
  state: `stateDiagram-v2
  [*] --> Draft
  Draft --> Waiting: sent
  Waiting --> Done: yes
  Waiting --> Draft: change it
  Done --> [*]`,
  class: `classDiagram
  class Heinzel {
    +String name
    +answer(question) String
  }
  class Task {
    +Date due
    +done() bool
  }
  Heinzel "1" --> "*" Task : works on
  Heinzel <|-- Crew`,
  er: `erDiagram
  PERSON ||--o{ NOTE : writes
  NOTE }o--o{ TAG : has
  NOTE {
    string title
    date changed
  }
  PERSON {
    string name
  }`,
  gantt: `gantt
  title Moving house
  dateFormat YYYY-MM-DD
  axisFormat %d %b
  section Before
  Pack the books :done, a1, 2027-01-04, 5d
  Cancel the power :active, a2, 2027-01-06, 3d
  section The day
  Van :crit, a3, after a1, 1d
  Unpack :a4, after a3, 4d`,
  pie: `pie showData title Where the week went
  "Meetings" : 14
  "Mail" : 7
  "Writing" : 11
  "Everything else" : 5`,
  mindmap: `mindmap
  root((Birthday))
    Food
      Cake
      Soup
    Guests
      Family
      Neighbours
    Music
      Playlist`,
  timeline: `timeline
  title A small garden
  2024 : Bought the seeds
  2025 : First beans : Too much rain
  2026 : Apple tree : Bees`,
  gitGraph: `gitGraph
  commit id: "start"
  branch letter
  commit id: "draft"
  commit id: "better"
  checkout main
  commit id: "typo"
  merge letter tag: "sent"
  commit id: "end"`,
};
export const GERMAN = {
  flowchart: `flowchart TD
  accTitle: Wie eine Rechnung bezahlt wird
  A[Rechnung kommt] --> B{Über 500 €?}
  B -->|Ja| C[Erst fragen]
  B -->|Nein| D[Überweisen]
  C --> D
  D --> E([Abgelegt])`,
  sequence: `sequenceDiagram
  actor K as Käthe
  participant H as Helga
  K->>H: Ist Dienstag frei?
  loop täglich
    H->>H: nachsehen
  end
  H-->>K: Ja, ab zwölf`,
  state: `stateDiagram-v2
  [*] --> Entwurf
  Entwurf --> Geprüft: ansehen
  state Geprüft {
    [*] --> Größe
    Größe --> Maß
  }
  Geprüft --> [*]`,
  class: `classDiagram
  class Tür {
    +int höhe
    +öffnen() bool
  }
  Gebäude *-- Tür : hat`,
  er: `erDiagram
  KÄUFERIN ||--o{ BESTELLUNG : "gibt auf"
  BESTELLUNG {
    string größe
    int menge
  }`,
  gantt: `gantt
  title Umzug
  dateFormat YYYY-MM-DD
  axisFormat %d.%m.
  section Vorher
  Bücher packen :a1, 2027-01-04, 5d
  Schlüssel übergeben :milestone, after a1, 0d
  section Danach
  Möbel aufbauen :after a1, 3d`,
  pie: `pie title Wo die Woche blieb
  "Gespräche" : 14
  "Büro" : 7
  "Übriges" : 5`,
  mindmap: `mindmap
  root((Fest))
    Essen
      Käsekuchen
    Gäste
      Übernachtung
    Musik`,
  timeline: `timeline
  title Ein kleiner Garten
  2024 : Samen gekauft
  2025 : Erste Möhren : Zu viel Regen
  2026 : Apfelbäume`,
  gitGraph: `gitGraph
  commit id: "Anfang"
  branch entwurf
  commit id: "Änderung"
  checkout main
  merge entwurf`,
};
/** A text with all of `kinds`, each under its name. */
export const text = (kinds: Record<string, string>) =>
  Object.entries(kinds)
    .map(([name, one]) => `### ${name}\n\n${block(one)}`)
    .join("\n\n");
export { block };
