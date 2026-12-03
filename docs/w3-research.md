# W3 research for caster.ink (2026-11-15)

Reading only: nothing was signed up for, bought or changed. Numbers come from the pages linked under each section,
checked on 2026-11-15. Several come from third-party summaries rather than the provider's own page; those are marked
"(third-party)". Prices change, so check the provider's page again before signing up.

This is not legal or tax advice. Where a question needs a lawyer or a tax adviser, it says so.

**Decided by you on 2026-11-15 (payment service changed on 2026-11-16):**
1. Payment service: **Stripe Managed Payments** (changed from Lemon Squeezy on 2026-11-16, because Lemon Squeezy is
   winding down). Checked in Stripe's docs that day: Payment Links with Managed Payments allow "customers choose what
   to pay"; donations aren't supported, so it's sold as a digital product with an eligible tax code (one option is
   `txcd_37071001`, an optional software maintenance agreement for updates only; which one is right is a tax
   question); custom checkout text isn't allowed; the seller's business must be in a supported country, and Stripe
   reviews eligibility; fee 3.5% on top of Stripe's card fee. Stripe has no licence keys, so the update service makes
   them. Pre-release builds: by licence key.
2. Hunyuan territory: **hide the demo's models and downloads in the EU, the UK and South Korea**, with a note like
   "More region support coming soon". You said the hosting server can tell a visitor's country; built in W4.
3. The questions for the hosting server are in section 3. Replaced on 2026-12-03 by `docs/server-setup.md` (not sent
   yet that day).

## 1. Payment services

### What the site needs (from the plan)

- Pay what you want, with **$25 prefilled** and the visitor able to change it.
- A clear **"No thanks, just download"** path. On caster.ink this can be the site's own button next to the pay box,
  so it works with any provider. Only itch.io has it built in.
- Opt-in **supporter names** for the ticker, so the checkout needs an optional text field, and later a way for the
  Discord bot to hear about new payments (a webhook).
- **Sales tax and VAT** handled.
- A way to get **pre-release builds** to supporters.

### The options, at a $25 payment

| Service | Fee per payment | At $25 you get (about) | Tax | Pay what you want, $25 prefilled | Name field, webhook |
|---|---|---|---|---|---|
| **Lemon Squeezy** | 5% + $0.50; "small additional fees" outside the US | $23.25 | Merchant of record: collects and pays sales tax and VAT for you | Yes: minimum + suggested price, shown in an editable field | Custom data in the checkout link, sent back in the order webhook |
| **Paddle** | 5% + $0.50 | $23.25 | Merchant of record | Not confirmed (found no Paddle page saying so) | Webhooks: not checked |
| **Gumroad** | 10% + $0.50 on direct sales; card processing on top, per one source (third-party) | about $21 | Merchant of record since 1 Jan 2025 (third-party) | Yes, "$5+"-style minimum; a suggested price exists on seller pages; $0 minimum not confirmed | Not checked |
| **itch.io** | Revenue share you choose, 0% to 100% (default 10%), plus payment processor about 2.9% + $0.30 (third-party) | $23.97 at 0%, $21.47 at 10% | In "collected by itch.io" mode, itch.io collects VAT and pays it; in "direct" mode you do | Yes, built in, including "No thanks, just take me to the downloads" | Not checked; the payment happens on itch.io's page, not caster.ink's |
| **Stripe Payment Links** | 2.9% + $0.30 (+1% international card, +1% currency conversion) | $23.97 | **You** handle tax. Stripe Tax adds 0.5% per payment, only where you're registered | Yes: "customers choose what to pay", with a preset amount and optional min/max | Optional custom fields (text, number, dropdown); webhooks |
| **Stripe Managed Payments** | 3.5% **plus** the normal Stripe fee above | about $23.09 | Merchant of record (Stripe's own, launched 2026) | Not confirmed for this mode | As Stripe |
| **GitHub Sponsors** | 0% for sponsors paying from personal accounts; up to 6% from organisation accounts | $25 | Not a merchant of record (tax on your side) | Not a pay box: sponsors pick a tier or a custom amount on GitHub | A tier can give sponsors access to a **private repository** automatically |
| **Ko-fi** | 0% platform fee on one-time donations; processor fees apply (third-party, numbers conflict) | about $23.97 | Not checked | Donation amounts; no $25-prefilled pay box confirmed | Not checked |

Notes:
- **Lemon Squeezy** belongs to Stripe since July 2024. One 2026 review says its development has slowed and Stripe is
  moving its merchant-of-record business into Stripe Managed Payments (third-party). It still runs, but it's worth
  watching.
- **"Merchant of record"** means the service is legally the seller. It charges the right sales tax or VAT in each
  country and pays it, so you don't register for VAT anywhere. Without one (Stripe Payment Links, GitHub Sponsors),
  you may have to register and file yourself, depending on where you live and where buyers are.
- **Is a pay-what-you-want payment a "sale" or a "donation"?** The download is free either way, but supporters get
  something (the Discord role, pre-release builds), so tax offices may treat it as a sale. That depends on your
  country: a question for a tax adviser. A merchant of record makes it mostly moot.

### Pre-release builds for supporters

Three ways, from the services above:
1. **The pay service delivers a file** (Lemon Squeezy, Gumroad): each new pre-release build is a new file or
   update on the product. Simple, but supporters get one link per payment.
2. **GitHub Sponsors private repository**: a sponsor tier grants access to a private repo where pre-release builds
   are published. Automatic and free, but only for people with a GitHub account, and only for sponsors (not
   one-time pay-box payers, unless you add them by hand).
3. **Discord role**: supporters get a role that can see a channel with the download links. Needs the Discord bot
   (already planned for names) to know who paid, via the pay service's webhook.

GPL lets supporters share these builds; you said that's fine.

### My suggestion (your decision)

- **Pay box: Lemon Squeezy.** It's the only one confirmed to do all four: merchant of record, a $25 prefilled amount
  the visitor can change, a hidden field for the supporter name, and a webhook for the bot, at 5% + $0.50. The
  "No thanks, just download" button stays on caster.ink itself. The risk is its future under Stripe. The fallback is
  Stripe Managed Payments, once it's confirmed to allow customer-chosen amounts.
- **Optionally, GitHub Sponsors next to it,** for monthly supporters and pre-release builds through a private repo,
  with 0% fees.
- Not itch.io for the main box: it can't put the pay box on caster.ink itself, which was the plan's design. It
  could still be a second place to download from.

Still needed from you for open question 1: which service, and which of the three pre-release routes.

Sources:
[Lemon Squeezy pricing](https://www.lemonsqueezy.com/pricing) ·
[Lemon Squeezy pay what you want](https://docs.lemonsqueezy.com/help/products/pay-what-you-want) ·
[Lemon Squeezy custom data](https://docs.lemonsqueezy.com/help/checkout/passing-custom-data) ·
[Lemon Squeezy webhook requests](https://docs.lemonsqueezy.com/help/webhooks/webhook-requests) ·
[Paddle fees (third-party)](https://dodopayments.com/blogs/paddle-fees-explained) ·
[Gumroad fees 2026 (third-party)](https://checkoutpage.com/blog/gumroad-fees) ·
[Gumroad: adding a product](https://gumroad.com/help/article/149-adding-a-product.html) ·
[itch.io payments docs](https://itch.io/docs/creators/payments) ·
[itch.io pricing docs](https://itch.io/docs/creators/pricing) ·
[Stripe pricing](https://stripe.com/pricing) ·
[Stripe pay what you want](https://docs.stripe.com/payments/checkout/pay-what-you-want.md) ·
[Stripe Payment Links customise](https://docs.stripe.com/payment-links/customize) ·
[Stripe Managed Payments pricing](https://support.stripe.com/questions/managed-payments-pricing) ·
[Stripe Managed Payments eligibility](https://docs.stripe.com/payments/managed-payments/eligibility) ·
[Lemon Squeezy after the Stripe acquisition (third-party)](https://www.creem.io/blog/lemonsqueezy-alternatives-after-stripe-acquisition) ·
[GitHub Sponsors fees](https://docs.github.com/en/sponsors/receiving-sponsorships-through-github-sponsors/about-github-sponsors-for-open-source-contributors) ·
[GitHub Sponsors tiers](https://docs.github.com/en/enterprise-cloud@latest/sponsors/receiving-sponsorships-through-github-sponsors/managing-your-sponsorship-tiers) ·
[Ko-fi pricing (third-party)](https://schoolmaker.com/blog/ko-fi-pricing)

## 2. Model licences: wording for the FAQ

Read in `vendor\Hunyuan3D-2GP\LICENSE` (Tencent Hunyuan 3D 2.0 Community License, release date 21 January 2025).

**The "usage cap" (section 4).** It isn't a cap on how much anyone uses Caster.Ink. It only concerns companies whose
products had more than 1 million monthly active users in the month before 21 January 2025; they need a separate
licence from Tencent. Suggested FAQ line:

> **Is there a usage limit?** No. Hunyuan3D's licence only asks companies whose products had more than 1 million
> monthly users in December 2024 to get a separate licence from Tencent. For everyone else, the Community License
> applies as written.

**The territory (sections 1(l), 2, 3, 5(c)).** The licence doesn't apply in the European Union, the United Kingdom or
South Korea. Suggested FAQ line, close to the README:

> **Can I use Caster.Ink in the EU, the UK or South Korea?** Caster.Ink's own code, yes. But the Hunyuan3D models it
> uses to build shapes and textures are licensed by Tencent everywhere except the EU, the UK and South Korea, so
> using them there, or using models made with them there, isn't covered by their licence.

**Needs a decision, and probably a lawyer: the website itself.** Section 5(c) says you must not "use, reproduce,
modify, distribute, or display" Hunyuan3D outputs outside the territory. The demo shows Hunyuan3D-made models, and
free roam lets visitors download them, to anyone, including visitors in the EU, UK and South Korea. Whether showing
or offering them on a website that people there can reach counts as "display outside the territory" is a legal
question I can't answer. Possible answers, for you to weigh with someone qualified:
- leave it as it is;
- show the demo's models and downloads only outside those three regions (needs location lookup on the hosting
  server, see section 3);
- or ask Tencent (hunyuan3d@tencent.com, the address in section 4).

**Other terms that touch the site and the download page** (for the accept step in W6 and the Download page):
- 3(a): everyone who gets Hunyuan3D works "or products or services using them" gets a copy of the licence.
- 3(d): distributions carry a "Notice" file with the exact notice text (the README already quotes it).
- 5(a): any licence or terms of use for distributing Hunyuan3D works must include the use restrictions of 5(a) and
  5(b) as enforceable terms, and tell users about them. That fits the planned accept step.
- 3(c): you're *encouraged* (not required) to say "Powered by Tencent Hunyuan".
- SDXL and SDXL-Lightning (CreativeML Open RAIL++-M): the README already says their use restrictions
  (Attachment A) must be passed on.

## 3. Questions for the hosting server

Replaced on 2026-12-03 by `docs/server-setup.md`, which has these questions reworded, eleven more, and the exact
setup the site needs. Kept here as written on 2026-11-15.

Facts to give first: the site is a folder of plain files (about 500 MB now, almost all of it the demo; free roam's
export downloads are 349 MB of that), on caster.ink, which you own.

**Hosting basics**
1. Which web server is it (nginx, Apache, Caddy, something else)?
2. How should I hand over the built folder: upload by SFTP or rsync, a git pull, a zip you unpack? How often may I
   update it?
3. Is there room for about 500 MB, growing (each new demo recording or release adds to it)?
4. Is there a monthly traffic limit? A full demo visit can load up to about 70 MB (the batch workflow); downloads of
   the app itself come from GitHub, not the hosting server.

**Domain and HTTPS**
5. Who points caster.ink at the server (DNS): the domain owner, or the server's owner? Which records are needed
   (A, AAAA)?
6. HTTPS is required: the demo's pretend server is a Service Worker, and browsers only allow those over HTTPS. Can
   a certificate (Let's Encrypt) be set up that renews by itself?

**Serving the demo correctly**
7. Can these file types be sent with the right type: `.js` as JavaScript (the Service Worker won't start otherwise),
   `.glb` as `model/gltf-binary`, `.json`, `.webp`, `.png`, `.stl`, `.zip`?
8. Can `.json` and `.js` be compressed (gzip or brotli)? The demo's recordings are large JSON files that compress
   well.
9. Caching: `/demo/sw.js` and the HTML pages should not be cached for long (so updates reach visitors), while the
   files under `/demo/tapes/` can be cached for a long time. Can that be set per folder?

**Supporter names and the later Discord bot**
10. Where should the names file live, and in what format (a small JSON file is my suggestion)? How will you edit it:
    upload a new copy, or edit on the server?
11. Later, the Discord bot will need to change that file. Can a small program run on the server (and which language
    is easiest to run there), or should the bot run elsewhere and upload the file?

**Analytics and privacy**
12. Can the server host Umami (it needs a small database, PostgreSQL or MySQL, and usually runs in Docker)?
13. Does the web server keep access logs with visitors' IP addresses, and for how long? The site promises no
    personal data, so the logs matter too.

**Only if you decide to limit the demo by region** (section 2)
14. Can the server tell roughly which country a visitor is in (a GeoIP database or a proxy like Cloudflare in
    front), to hide the demo's models and downloads in the EU, the UK and South Korea? (You confirmed it can.)
    What the site needs from it (added in W4, 2026-11-15):
    - an address `/geo.json` that answers `{"country": "DE"}` with the visitor's two-letter country code; the pages
      use it to show or hide the demo, and hide it when the answer is missing;
    - and, because a page check alone can be bypassed by fetching files directly, for visitors from the EU, the UK
      and South Korea: refuse `/demo/tapes/` and `/img/still-*` on the server itself (for example with a 403).

**Running it**
15. Backups, and who to contact if the site is down.
16. Could there be a test address (for example `test.caster.ink`) to check a new version before it goes live?
