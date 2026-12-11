# Putting your Press Box site online

Press Box publishes to **GitHub Pages**: a free website at `https://<your-github-name>.github.io/<name>/`. Once it's set
up, it updates itself as you play. Setup takes about five minutes, and you only do it once.

**Why GitHub Pages?** It's free, there's no server to run, and it takes sites with tens of thousands of pages (a full
MLB save is about 23,000). Netlify's free plan only allows about 20 updates a month, and Cloudflare Pages' free plan
stops at 20,000 files, so a full save doesn't fit.

## 1. Make a free GitHub account

Sign up at <https://github.com/signup> if you don't have an account. Your username becomes part of the web address.

## 2. Create an access token

The token lets Press Box create the website and upload to it, so you never have to use GitHub yourself.

1. Open <https://github.com/settings/tokens/new?scopes=public_repo&description=Press%20Box> while signed in.
   (That's **Settings > Developer settings > Personal access tokens > Tokens (classic) > Generate new token
   (classic)**, with the right box already ticked.)
2. **Note:** `Press Box`. **Expiration:** your choice; with "No expiration" you never have to redo this. When a
   token expires, publishing stops until you paste a new one.
3. Under **Select scopes**, only **public_repo** should be ticked. That's all Press Box needs: it can create and
   update your public repositories, and it can't read private ones or change your account.
4. Click **Generate token** at the bottom and copy the token (it starts with `ghp_`). GitHub shows it only once.

## 3. Turn on publishing in Press Box

On the dashboard (`http://localhost:8000/add.html`):

1. Under **Put your site online**, paste the token and choose a **repository name**, such as `ootp-press-box`. It
   becomes the end of the address: `https://<you>.github.io/ootp-press-box/`.
2. Optional: tick **Publish automatically after each update**. Press Box then publishes after a site rebuilds,
   waiting at least the number of minutes you set between publishes (default 30). GitHub Pages has a soft limit of
   10 updates an hour, so don't go much below 10 minutes.
3. Click **Save**.
4. Under **Your saves**, tick **Publish online** next to each save you want on the site. A save has to be built first.
5. Click **Publish now**.

The first publish uploads everything: about 380 MB for a full MLB save, so it can take 5 to 20 minutes on a home
connection. The dashboard shows progress. When it finishes, GitHub needs a minute or two (the very first time, up to
about 10) to put the site online, then the link under the button works. Later publishes upload only pages that
changed, usually a few minutes' work.

On the published site, the front page lists the saves you published, and the ⇄ menu in the header switches between
them, just like on your computer.

## Good to know

- **It's public.** Anyone with the link can read the site, and the repository on GitHub is public too (free GitHub
  Pages requires that). It holds only the generated site: no saves, no settings, no API keys.
- **Logos and photos are off by default.** OOTP's team logos and player photos can be licensed artwork (MLB and
  player likenesses in licensed versions of the game). Published sites show team colors instead. The **Include team
  logos and player photos** box puts them back; only tick it if you're sure that's OK for your game's files.
- **Size limit.** GitHub Pages sites can be up to 1 GB. A full MLB save is about 380 MB without images, so two
  full saves fit. Press Box stops with a message before going over.
- **Bandwidth.** GitHub allows about 100 GB of visits a month, which is plenty for a league site.
- **Your computer does the work.** Builds and publishes happen on your computer, so the online site updates only
  while Press Box is running (turn on **Start Press Box when I log in** under Settings).
- **The token stays on your computer**, in `secrets.json` in Press Box's folder. You can revoke it any time at
  <https://github.com/settings/tokens>.
- **Your own domain.** In the repository on GitHub: **Settings > Pages > Custom domain**. GitHub's guide:
  <https://docs.github.com/pages/configuring-a-custom-domain-for-your-github-pages-site>.

## Stopping or removing it

- **Stop publishing one save:** untick **Publish online** next to it. It disappears from the site at the next publish.
- **Take the whole site down:** on GitHub, open the repository, go to **Settings**, scroll to the bottom, and click
  **Delete this repository**. Then clear the token in Press Box, or revoke it on GitHub.

## Troubleshooting

| Message | What to do |
|---|---|
| "GitHub rejected the token (401)" | The token expired or was mistyped. Make a new one (step 2) and paste it. |
| "... is a private repository" | Pick a different repository name, or make that repository public on GitHub. |
| "couldn't turn on GitHub Pages" | In the repository on GitHub: **Settings > Pages**, set **Branch** to `gh-pages` and folder `/ (root)`, then **Save**. |
| The link shows GitHub's 404 page | Wait a few minutes after the first publish. Check **Settings > Pages** in the repository for the status. |
| "GitHub asked us to slow down" | Nothing to do: Press Box waits and carries on by itself. |

## Other hosts

Each save's site is plain HTML, in Press Box's `sites` folder (`%LOCALAPPDATA%\Press Box\sites` on Windows,
`~/Library/Application Support/Press Box/sites.noindex` on a Mac). You can upload that folder to any static host
yourself. Keep in mind:

- **Netlify:** allows about 20 deploys a month on the free plan.
- **Cloudflare Pages:** caps a free site at 20,000 files, so a full MLB save doesn't fit.
