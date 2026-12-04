// Site settings that change outside the code. Empty values switch the matching feature off.
export const SITE = {
  name: "Caster.Ink",
  repo: "https://github.com/Caster-Ink/Caster.Ink",
  // Stripe Payment Link (Managed Payments on, "customers choose what to pay", suggested $25). Its "after payment"
  // setting should send buyers to https://caster.ink/thanks/?session_id={CHECKOUT_SESSION_ID}. Empty until the
  // Stripe account exists: the Support button then says payments open at launch; "No thanks, just download" works.
  stripePaymentLink: "https://buy.stripe.com/bJe4gB2L840zclZf1J14400",
  // The update service on the hosting server (W6, not built yet). The /thanks/ page asks it for the supporter's
  // licence key and sends it the optional name. Empty: the thanks page says keys aren't ready yet.
  updateServiceUrl: "",
  // The names file on the hosting server: { "supporters": [ { "name": "..." }, ... ] }, newest first.
  supportersUrl: "/supporters.json",
  // The Windows setup program on the hosting server (/downloads/, region-gated there too). A new build: change these
  // three, then upload it with server\upload-download.ps1.
  windowsSetup: {
    file: "CasterInk-Setup-0.1.0.exe",
    size: "50.9 MB",
    sha256: "c5d2037a392a262a9586b0234a10d10e6342d1fc1385580860a0a7979ce8d910",
  },
  // Discord invite, once the server opens.
  discordUrl: "",
  // Umami (self-hosted, no cookies). Both empty: no analytics script at all.
  umamiSrc: "",
  umamiWebsiteId: "",
};

// The site's navigation, shared by the site pages (layouts/Base.astro) and the docs header
// (components/docs/SiteNav.astro). There is no "Demo" item: the demo is on Home, and /demo/ is reached from there.
export const SITE_NAV = [
  { href: "/", label: "Home" },
  { href: "/download/", label: "Download" },
  { href: "/docs/", label: "Docs" },
  { href: "/roadmap/", label: "Roadmap" },
  { href: "/news/", label: "News" },
  { href: "/support/", label: "Support" },
  { href: "/supporters/", label: "Supporters" },
];
