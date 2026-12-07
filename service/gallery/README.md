# Traveller gallery

The website where players get their traveller's share code and post it for others:

- `/` (index.html, built by `node build.js` from `src/travcode.html`): **Get my traveller** opens the file box and copies
  the save folder's address; the player pastes it, selects everything, and the page reads their newest save right in the
  browser. Nothing is uploaded until they press **Post to the gallery**, and then only the code (parts, colours, name) and
  the screenshot they chose.
- `/gallery.html`: every posted traveller, newest first, with search, Copy code, Copy for Discord, Report, and Remove for
  the person who posted it (the browser they posted from keeps a key).
- `/admin.html`: yours. Pictures waiting for your check, reported travellers, hide / put back / delete.

DryDock posts here too (Traveller › Share › Post to the gallery), with its own picture of the traveller.

## Setting it up (once)

1. **Netlify site**: Add new site, Import an existing project, pick GitHub and this repository.
   - Base directory: `service/gallery`. Build command: leave empty. Publish directory: `service/gallery/public`.
   - Site name (Site configuration, Change site name): `harmonious-travellers`, so the address is
     `https://harmonious-travellers.netlify.app`. If that name is taken, pick another and tell the developer, so DryDock
     and the Claude-hosted code page point at it (`GALLERY_SITE` in `src/app.html` and `build.js`,
     `defaultGalleryService` in `desktop/gallery.go`).
2. **Environment variables** (Site configuration, Environment variables):
   - `ADMIN_TOKEN`: a long password only you know (16 characters or more). It opens `/admin.html`. Never put it in GitHub.
   - `IP_SALT` (optional but good): any random text. Addresses are only ever kept as a hash mixed with it.
   - `HOLD_PICTURES` (optional): `0` to show pictures straight away. By default they wait for you.
   - `REPORTS_TO_HIDE` (optional): how many people must report a traveller before it hides itself (default 3).
   - `NOTIFY_DISCORD_WEBHOOK` (recommended): a Discord webhook, so you hear about every picture waiting for your
     approval (the picture comes with the message) and every traveller hidden by reports. In Discord: make a private
     channel only you (and your moderators) can see, then its gear › Integrations › Webhooks › New Webhook › Copy Webhook
     URL. Paste that as the value and tick Contains secret values.
   Then Deploys, Trigger deploy.
3. Netlify Blobs (where posts and pictures are kept) needs nothing set up: it comes with the site.
4. Your own address: Domain management, Add a domain, if you want one (for example `travellers.yoursite.com`). Tell the
   developer if you do, so DryDock and the code page link there.

## Looking after it

- With the Discord webhook set, each picture to check arrives in your channel with a link to `/admin.html`. Without it,
  open `/admin.html` now and then. On the gallery the card says "Picture waiting for approval" meanwhile. **Pictures waiting** are screenshots and DryDock pictures nobody sees until you press
  **Show the picture**; until then the card shows the traveller's colours.
- Manage links: whoever posts a traveller gets a private link (`/manage.html#t=…&k=…`) to rename it, change its "Shared by"
  credit, put up a new picture (it waits for you again) or remove it. On the website it shows after posting; DryDock shows
  it and keeps it (Traveller › Share › Manage my gallery card). For a traveller you posted for someone else (like Dre's),
  press **Make a manage link** on the admin page and send them the link privately; any older link for it stops working.
- Three reports from different people hide a traveller until you look (**Put it back** clears its reports and keeps it
  up). **Delete** removes it for good.
- Limits: 6 posts and 20 reports an hour from one place; pictures JPEG/PNG/WebP up to 1.5 MB (the page shrinks
  screenshots to 1200 px WebP first, which also drops photo data such as location).

## Notes

- Kept: the code, the name in it, a colour summary, the picture, when it was posted, whether it came from DryDock,
  reports (reason, note, date) and a salted hash of the poster's and reporters' addresses for the limits. Not kept:
  addresses, accounts, emails, anything else from the save.
- The list the gallery shows is one stored file updated on each post; if two people post in the same instant one may be
  missing from it. **Rebuild the gallery list** at the bottom of the admin page fixes that.
- `test/e2e/test_gallery.js <fixture dir>` runs these functions on a stand-in store, the three pages in a browser and
  DryDock's Post to the gallery against them.

## The counter

The front page counts each traveller made from a save once (only a hash of the code is kept, as `made/<id>`, with the total in `stats`) and shows it beside "Or do it right here", with how many are in the gallery. The gallery shows the same number beside its own count. `GET /api/stats` gives both.
