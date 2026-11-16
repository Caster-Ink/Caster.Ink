// Site settings that change outside the code. Empty values switch the matching feature off.
export const SITE = {
  name: "Caster.Ink",
  repo: "https://github.com/eeveere/Caster.Ink",
  // Stripe Payment Link (Managed Payments on, "customers choose what to pay", suggested $25). Its "after payment"
  // setting should send buyers to https://caster.ink/thanks/?session_id={CHECKOUT_SESSION_ID}. Empty until the
  // Stripe account exists: the Support button then says payments open at launch; "No thanks, just download" works.
  stripePaymentLink: "",
  // The update service on the hosting server (W6, not built yet). The /thanks/ page asks it for the supporter's
  // licence key and sends it the optional name. Empty: the thanks page says keys aren't ready yet.
  updateServiceUrl: "",
  // The names file on the hosting server: { "supporters": [ { "name": "..." }, ... ] }, newest first.
  supportersUrl: "/supporters.json",
  // Discord invite, once the server opens.
  discordUrl: "",
  // Umami (self-hosted, no cookies). Both empty: no analytics script at all.
  umamiSrc: "",
  umamiWebsiteId: "",
};
