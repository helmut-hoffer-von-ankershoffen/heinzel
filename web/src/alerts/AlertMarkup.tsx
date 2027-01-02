// The host rebuilds this fragment from static display elements. Its document has an opaque origin,
// no scripting, no forms, and only embedded images. All answer controls live outside this frame.
const head = `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><meta name="referrer" content="no-referrer"><style>:root{color-scheme:light dark}body{margin:8px;font:14px/1.4 system-ui}svg,img{max-width:100%}table{border-collapse:collapse}th,td{padding:3px 6px;text-align:start}figure{margin:0}</style>`;

export function AlertMarkup({ html, title }: { html: string; title: string }) {
  return (
    <iframe
      sandbox=""
      referrerPolicy="no-referrer"
      title={title}
      srcDoc={head + html}
      className="my-2 block h-44 w-full rounded-md border border-border"
    />
  );
}
