# Local Browser Credentials

Use a Bilibili Cookie only when the player API reports `need_login_subtitle` or when the browser shows subtitles but anonymous API calls do not.

## Safe Handling

Treat `SESSDATA` as a login token. Do not paste it into source files, commit it, include it in screenshots, or store it in shared notes. Each user should provide their own Cookie from their own logged-in browser session.

Preferred local storage is an ignored file:

```text
.local/bilibili-cookie.txt
```

That file can contain any of these forms:

```text
Cookie: SESSDATA=...; DedeUserID=...; DedeUserID__ckMd5=...
```

```text
SESSDATA=...; DedeUserID=...; DedeUserID__ckMd5=...
```

Copied Chrome cookie table rows are also accepted:

```text
DedeUserID    123456    .bilibili.com    /
SESSDATA      fake      .bilibili.com    /
```

Copied cURL commands are accepted if they include a `Cookie:` request header.

## Getting Cookies From Chrome or Edge

Option A: Cookies panel

1. Log in to Bilibili in the browser.
2. Open the target video page and confirm subtitles are visible in the player.
3. Open DevTools.
4. Go to Application > Storage > Cookies.
5. Select `https://www.bilibili.com`.
6. Copy at least `SESSDATA` and `DedeUserID`. Include `DedeUserID__ckMd5`, `bili_jct`, and `sid` if present.
7. Save the values as a `Cookie:` line in `.local/bilibili-cookie.txt`.

Option B: Network request

1. Open DevTools before loading the video.
2. Go to Network, reload the page, and filter for `x/player/wbi/v2` or `subtitle`.
3. Select the request that returns subtitle metadata.
4. Copy the request as cURL or copy the `Cookie` request header.
5. Save it in an ignored local file and pass it with `--cookie-file`.

## Revocation

If a Cookie was exposed in a shared channel, log out from Bilibili sessions or rotate the session from account security settings before sharing the repository.

## X cURL Requests

For X post capture, prefer saving the full `TweetResultByRestId` request copied from DevTools:

```text
.local/x-request.curl
```

Use Network > Fetch/XHR, search for the post id, and copy the GraphQL request whose URL contains `TweetResultByRestId`. `TweetDetail` is useful for conversation context, but the single-post script expects `TweetResultByRestId` as the default template.

Do not commit copied X requests. They usually contain `auth_token`, `ct0`, `authorization`, and CSRF headers.
