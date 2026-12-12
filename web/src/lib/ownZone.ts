/**
 * The browser's own time zone as an IANA name. A machine set to GMT can report a bare zero offset ("+00:00"), which
 * the server does not accept as a zone: that, and no zone at all, is "UTC".
 */
export function ownZone(): string {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return !zone || /^[+-]00(:?00)?$/.test(zone) ? "UTC" : zone;
}
