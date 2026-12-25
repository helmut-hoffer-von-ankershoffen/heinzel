// A synthetic contribution exercises the host contract without any installed feature plugin.
export async function contributePanel(page, { delay = 0 } = {}) {
  const bundle = `/plugin-assets/specimen/${"a".repeat(64)}/index.js`;
  await page.route("**/api/system/ui/views**", (route) =>
    route.fulfill({
      json: [
        {
          id: "specimen:inspector",
          module: "specimen",
          plugin: "heinzel-unforeseen",
          title: "Specimen",
          fallback: "Specimen is unavailable",
          slot: "panel",
          order: 500,
          refresh: 60,
          abi: 1,
          section: null,
          route: null,
          bundle,
          styles: [],
          actions: {},
          source: null,
          problem: null,
        },
      ],
    }),
  );
  await page.route("**/api/system/ui/actions**", (route) =>
    route.fulfill({
      json: [
        {
          id: "specimen:inspect",
          module: "specimen",
          plugin: "heinzel-unforeseen",
          order: 500,
          refresh: 60,
          problem: null,
          slots: { header: true },
          label: "Specimen",
          icon: "star",
          badge: 0,
          effect: { kind: "navigate", path: "/?panel=specimen:inspector" },
        },
      ],
    }),
  );
  await page.route(`**${bundle}`, async (route) => {
    if (delay) await new Promise((resolve) => setTimeout(resolve, delay));
    await route.fulfill({
      contentType: "text/javascript",
      body: `
    export default sdk => function Specimen({onClose}) {
      const e=sdk.React.createElement;
      return e("section",{"aria-label":"Specimen"},
        e("header",{style:{display:"flex",justifyContent:"space-between",padding:12}},
          e("h2",null,"Specimen"),e(sdk.Button,{onClick:onClose,"aria-label":"Close Specimen"},"Close")),
        e("div",{style:{minHeight:620,padding:16}},"A synthetic contributed panel"));
    }`,
    });
  });
}

/** One made-up plugin page named `title` at /plugins/specimen, beside what the server really lists. */
export async function contributePage(page, title) {
  await page.route("**/api/system/ui/views**", async (route) => {
    const response = await route.fetch();
    const view = { id: "specimen:page", module: "specimen", plugin: "heinzel-unforeseen", title };
    const place = { slot: "page", route: "/plugins/specimen", order: 500, refresh: 60, abi: 1, section: null };
    const rest = { fallback: "Specimen is unavailable", bundle: null, styles: [], actions: {}, source: null };
    await route.fulfill({
      response,
      json: [...(await response.json()), { ...view, ...place, ...rest, problem: null }],
    });
  });
}
