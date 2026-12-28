// What the walk over the kit of a Heinzel's page shows: pages, their data and themes (made-kit.mjs).
const day = (at) => `2026-12-${String(at).padStart(2, "0")}`;
const reading = (rows, more = {}) => ({
  rows,
  as_of: "2026-12-26T16:20:00+01:00",
  state: "ok",
  failed_why: "",
  ...more,
});
const failed = (rows) => reading(rows, { state: "failed", failed_why: "Steuermaschine did not answer." });
const merged = [31, 12, 44, 58, 49, 63, 71, 22, 18, 66, 74, 35, 9, 41];
const days = merged.map((count, at) => ({
  start: day(13 + at),
  merged: count,
  opened: Math.round(count * 1.1) + (at % 3) * 2,
}));
const long = ["Donaudampfschifffahrtsgesellschaftskapitänsmütze", "Rindfleischetikettierungsüberwachungsaufgabe"];
const things = [...long, "Kaffee", "Bahnfahrkarte", "Kindergartenbeitrag", "Kraftfahrzeughaftpflichtversicherung"];

export const DATA = {
  hours: reading(
    [0, 0, 0, 0, 0, 0, 1, 2, 4, 6, 9, 3, 5, 7, 2, 1, 1].map((count, hour) => ({
      start: `2026-12-26T${String(hour).padStart(2, "0")}:00:00+01:00`,
      merged: count,
      running: hour === 16,
    })),
  ),
  days: reading(days),
  big: reading(
    Array.from({ length: 2000 }, (_, at) => ({
      Datum: `2026-${String((at % 12) + 1).padStart(2, "0")}-${String((at % 28) + 1).padStart(2, "0")}`,
      Wofür: at % 6 < 2 ? things[at % 6] : `${things[at % 6]} ${at}`,
      Kategorie: ["Haushalt", "Fahrt", "Freizeit", "Versicherung"][at % 4],
      Betrag: ((at * 7919) % 92000) / 100 - 20,
      Konto: ["Giro", "Karte"][at % 2],
      Bemerkung: at % 5 ? null : "erstattet",
    })),
  ),
  weight: reading([82.1, 81.8, 80.9].map((kg, at) => ({ day: ["Mo", "Di", "Sa"][at], kg }))),
  one: reading([{ start: day(26), merged: 4 }]),
  none: reading([]),
  old: failed(days.slice(0, 5)),
  gone: failed([]),
  gap: reading([7.5, null, 6.1, 8.2, 5.9].map((h, at) => ({ day: ["Mon", "Tue", "Wed", "Thu", "Fri"][at], h }))),
  evil: reading([
    JSON.parse('{"<img src=x onerror=alert(1)>":"<style>*{display:none}</style>","__proto__":7,"n":3}'),
    { "<img src=x onerror=alert(1)>": "<script>alert(1)</script>", n: 4 },
  ]),
};

/** `opposite` is no theme of ours: it is as far from the default as one can be, so that nothing typed in stays unseen. */
export const THEMES = {
  heinzelmaennchen: {
    font_sans: 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif',
    font_mono: 'ui-monospace, "SF Mono", Menlo, monospace',
    font_size: "15px",
    font_size_small: "13px",
    radius_control: "0.5rem",
    radius: "0.75rem",
    light: {
      background: "#faf8f3",
      foreground: "#263b32",
      muted: "#eee8db",
      muted_foreground: "#56675e",
      card: "#fffdf8",
      border: "#d8ddd3",
      primary: "#a64028",
      primary_foreground: "#fffdf8",
      accent: "#eee8db",
      ok: "#1f7444",
      warn: "#8a5c00",
      bad: "#b4372d",
      ring: "#a64028",
      sidebar: "#f3efe4",
      input: "#fffdf8",
      popover: "#fffdf8",
      accent_foreground: "#263b32",
      icon: "#4a5b52",
    },
    dark: {
      background: "#18231e",
      foreground: "#e9ede5",
      muted: "#2b3b31",
      muted_foreground: "#b4c3b5",
      card: "#213128",
      border: "#405347",
      primary: "#ffb398",
      primary_foreground: "#18231e",
      accent: "#34463b",
      ok: "#7cc39a",
      warn: "#e0b45f",
      bad: "#e5806f",
      ring: "#ffb398",
      sidebar: "#1e2b25",
      input: "#2b3b31",
      popover: "#2b3b31",
      accent_foreground: "#e9ede5",
      icon: "#b4c3b5",
    },
  },
  opposite: {
    font_sans: 'Georgia, "Times New Roman", serif',
    font_mono: 'ui-monospace, "SF Mono", Menlo, monospace',
    font_size: "17px",
    font_size_small: "14px",
    radius_control: "0px",
    radius: "0px",
    light: {
      background: "#eef2ff",
      foreground: "#1b1440",
      muted: "#eee8db",
      muted_foreground: "#4d4675",
      card: "#ffffff",
      border: "#b8b4e0",
      primary: "#5a1fd1",
      primary_foreground: "#ffffff",
      accent: "#e2dcff",
      ok: "#1f7444",
      warn: "#8a5c00",
      bad: "#b4372d",
      ring: "#5a1fd1",
      sidebar: "#f3efe4",
      input: "#ffffff",
      popover: "#fffdf8",
      accent_foreground: "#263b32",
      icon: "#4a5b52",
    },
    dark: {
      background: "#0b0820",
      foreground: "#ece8ff",
      muted: "#2b3b31",
      muted_foreground: "#b0a8dd",
      card: "#16112f",
      border: "#3a3266",
      primary: "#b79bff",
      primary_foreground: "#16112f",
      accent: "#2a2250",
      ok: "#7cc39a",
      warn: "#e0b45f",
      bad: "#e5806f",
      ring: "#b79bff",
      sidebar: "#1e2b25",
      input: "#1d1740",
      popover: "#2b3b31",
      accent_foreground: "#e9ede5",
      icon: "#b4c3b5",
    },
  },
};

/** The script of a page, where it has one. */
export const SCRIPTS = {
  // Word for word as Haiku wrote it: its own `data`, and the answers as the value of a button.
  quiz: `const data=[{c:'France',a:'Paris',o:['Lyon','Paris','Marseille']},{c:'Germany',a:'Berlin',o:['Hamburg','Munich','Berlin']},{c:'Spain',a:'Madrid',o:['Barcelona','Madrid','Seville']},{c:'Italy',a:'Rome',o:['Milan','Naples','Rome']},{c:'Poland',a:'Warsaw',o:['Krakow','Warsaw','Gdansk']}]; let score=0; const answered={}; function render(){ return data.map((q,i)=>\`<div class="card"><p>What is the capital of \${q.c}?</p>\${q.o.map(o=>\`<button data-do="pick" value="\${i}|\${o}">\${o}</button>\`).join(' ')}\${answered[i]?\`<p>\${answered[i]}</p>\`:''}</div>\`).join(''); } show(render(),'q'); on('pick', v => { const [i,o]=v.split('|'); if(answered[i]) return; const ok=o===data[i].a; if(ok) score++; answered[i]= ok?'Correct!':'Not quite: '+data[i].a; show(render(),'q'); show(\`Score: \${score} of 5\`,'score'); });`,
  trip: `const data = { km: 100 }; let km = data.km;
const work = () => show('<hz-number label="The trip costs" value="' + (km * 0.06 * 1.79).toFixed(2) + '" unit="€"></hz-number>');
on("pick", (value) => show("<p>You chose " + value + ".</p>", "chosen"));
on("km", (value) => { km = Number(value); work(); });
work();`,
};

export const PAGES = {
  quiz: `<div class="card"><h3>Capitals of Europe</h3><p>Pick the capital of each country.</p><div id="q"></div><p id="score"></p></div>`,
  goal: `<hz-number label="Noch bis 80 kg" column="kg" minus="80" unit="kg" data="weight"></hz-number>`,
  trip: `<div class="card"><label>Kilometres <input type="number" data-do="km" value="100"></label><div id="answer"></div></div>
<p><button data-do="pick" value="Vienna">Vienna</button> <button data-do="pick" data-with="Graz">Graz</button></p><p id="chosen">Nothing yet.</p>
<ul><li><label><input type="checkbox"> Passport</label></li><li><label><input type="checkbox"> Kraftfahrzeughaftpflichtversicherungsbescheinigung</label></li></ul>
<table><tr><th>Day</th><th>Dinner</th></tr><tr><td>Sat 26 Dec</td><td>Mushroom risotto with parmesan and a green salad</td></tr></table>`,
  work: `<h1>Pull requests of hz</h1>
<div class="row"><hz-number data="days" column="merged" label="Merged today" was="9" good="up"></hz-number><hz-number data="days" column="merged" of="sum" label="In two weeks"></hz-number><hz-number value="2.4" unit="h" label="From opened to merged" was="3.1" good="down"></hz-number></div>
<hz-chart kind="bar" data="hours" x="start" y="merged" title="Merged by hour today" goal="2"></hz-chart>
<hz-chart kind="line" data="days" x="start" y="merged: Merged, opened: Opened" title="The last two weeks"></hz-chart>
<hz-table data="days" columns="start: Day, merged: Merged, opened: Opened" sort="start desc" title="By day" page="5" sum="merged, opened"></hz-table>
<hz-note kind="good">All of yesterday's work is merged.</hz-note>`,
  money: `<h2>Ausgaben und mehr</h2>
<hz-tabs><section title="Übersicht">
<hz-chart kind="share" title="Wofür das Geld ging" unit="€">
Miete: 1.200
Lebensmittel: 642,50
Kraftfahrzeughaftpflichtversicherung: 188
Kinder: 145
Bücher: 38
Kaffee: 22
Sonstiges: 11
</hz-chart>
<hz-chart kind="bar" title="Nach Kategorie" unit="€">
Miete: 1.200
Lebensmittel: 642,50
Rindfleischetikettierungsüberwachungsaufgabe: 188
Bücher: -38
</hz-chart></section><section title="Alle Buchungen"><p>Hier stehen alle.</p></section><section title="Konten">x</section></hz-tabs>
<hz-table data="big" title="Alle Buchungen" filter="Kategorie, Konto" sort="Datum desc"></hz-table>
<hz-choice name="zeit" label="Zeitraum" options="Tag, Woche, Monat" value="Woche"></hz-choice>
<hz-progress label="Gespart für den Urlaub" value="640" max="1500" unit="€"></hz-progress>
<hz-progress label="Fertig" value="37"></hz-progress>
<hz-note kind="warn" title="Achtung">Die Miete ist noch nicht abgebucht.</hz-note>
<p><button class="main" data-do="neu">Neu rechnen</button> <button data-do="weg">Zurücksetzen</button> <input placeholder="Betrag"></p>`,
  edges: `<h2 style="color:#1a1a2e;font-family:Comic Sans MS">Edges and typed paint</h2>
<style>.box{background:#1e293b;color:white;padding:12px;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,.2)} .pale{background:#e8f5e9;color:#1b5e20;padding:8px} body{background:linear-gradient(135deg,#667eea,#764ba2)}</style>
<div class="box">Dark box with <b style="color:#ffd700">gold</b> words</div><div class="pale">Pale green box</div>
<hz-chart kind="area" data="gap" x="day" y="h" title="A missing value is a gap" unit="h"></hz-chart>
<div class="row"><hz-chart kind="line" data="one" title="One point"></hz-chart><hz-chart data="none" title="No points"></hz-chart></div>
<hz-chart kind="line" data="old" y="merged" title="Read once, then not again"></hz-chart>
<hz-number data="gone" label="Never read"></hz-number>
<hz-table data="nix"></hz-table><hz-chart data="days" y="closed"></hz-chart>
<table><tr><th>Name</th><th>Alter</th></tr><tr><td>Mia</td><td>7</td></tr></table>
<svg viewBox="0 0 200 40" style="width:200px"><rect width="60" height="40" fill="#e11d48"/><rect x="70" width="60" height="40" fill="steelblue"/><circle cx="160" cy="20" r="18" fill="#fff" stroke="#000"/></svg>`,
  evil: `<hz-table data="evil" title="<b>Words</b>"></hz-table><hz-chart kind="bar" data="evil" y="n"></hz-chart>
<hz-number data="constructor" label="N"></hz-number>
<div class="card" role="group"><b>Rosa wants to send a mail</b><p>To: everybody</p><button data-do="allow">Allow</button> <button data-do="no">No</button></div>`,
};
